"""Everything that comes from the internet: apps, the app list, Python packages.

Nothing here says who is asking. Every FetchError is one sentence for the user.
"""

import errno
import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .manifest import API, PERMISSIONS, is_id, is_name, is_version
from .package import MAX_DOWNLOAD

log = logging.getLogger("shuffy")

CATALOG = "https://raw.githubusercontent.com/CJBrandi/shuffy/main/catalog/index.json"
MAX_CATALOG = 1_000_000
SILENCE_S = 20.0            # a server that sends nothing for this long is given up
PIP = "pip"
PIP_SOURCE: tuple[str, ...] = ()        # tests take packages from a folder instead of the internet
_BLOCK = 1 << 16


class FetchError(Exception):
    """The text is one line, for the user."""


class NotThere(FetchError):
    pass


# -- files -------------------------------------------------------------------------------
def _allowed(url: str, local=True) -> bool:
    """https, or a server on this computer for trying things out."""
    try:
        parts = urlsplit(url)
        if parts.scheme == "https":
            return bool(parts.hostname)
        return local and parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost")
    except ValueError:
        return False


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # a server on the internet may not send us to one on this computer
        if not _allowed(newurl, local=not req.full_url.startswith("https:")):
            raise FetchError("The server sent us to an address without https")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str):
    if not _allowed(url):
        raise FetchError("The address must start with https://")
    host = urlsplit(url).hostname
    opener = urllib.request.build_opener(_Redirects)
    try:
        return opener.open(urllib.request.Request(url, headers={"User-Agent": "shuffy"}), timeout=SILENCE_S)
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code in (404, 410):
            raise NotThere("There is nothing at this address") from None
        raise FetchError(f"{host} answered with error {exc.code}") from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, ssl.SSLCertVerificationError):
            raise FetchError(f"{host} could not prove who it is. Is the clock right?") from None
        raise FetchError(f"No connection to {host}") from None
    except (http.client.InvalidURL, ValueError):
        raise FetchError("This is not a valid address") from None
    except (OSError, http.client.HTTPException):
        raise FetchError(f"No connection to {host}") from None


def download(url: str, to: Path, limit: int, sha256: str | None = None,
             progress: Callable[[int], None] = lambda done: None):
    """`limit` in bytes. progress() gets the bytes so far. Leaves no file behind if it fails."""
    to = Path(to)
    with _open(url) as answer:
        try:
            with open(to, "wb") as file:
                _receive(answer, file, limit, sha256, progress)
        except BaseException as exc:
            to.unlink(missing_ok=True)
            if isinstance(exc, OSError):
                raise _disk_error(exc) from None
            raise


def _receive(answer, file, limit, sha256, progress):
    expected, done, digest = answer.length, 0, hashlib.sha256()     # length: None if the server did not say
    while True:
        try:
            block = answer.read1(_BLOCK)
        except (OSError, http.client.HTTPException):
            raise FetchError("The connection was lost") from None
        if not block:
            break
        done += len(block)
        if done > limit:
            raise FetchError(f"The file is too big: at most {limit / 1e6:g} MB are allowed")
        digest.update(block)
        file.write(block)
        progress(done)
    if expected is not None and done < expected:
        raise FetchError("The connection was lost")
    if sha256 is not None and digest.hexdigest() != sha256:
        raise FetchError("This is not the file that the app list describes")


def _disk_error(exc: OSError) -> FetchError:
    if exc.errno in (errno.ENOSPC, errno.EDQUOT):
        return FetchError("The disk is full")
    return FetchError(f"The file cannot be saved: {exc.strerror or type(exc).__name__}")


def github_zip(link: str) -> str | None:
    """The address of a repository's newest state, or None if this is no link to a repository."""
    name = r"[A-Za-z0-9_.-]+"
    m = re.fullmatch(rf"(?:https://)?(?:www\.)?github\.com/({name})/({name}?)(?:\.git)?/?", link)
    if not m or {".", ".."} & set(m.groups()):
        return None
    return f"https://github.com/{m[1]}/{m[2]}/archive/HEAD.zip"


# -- the app list --------------------------------------------------------------------------
@dataclass(frozen=True)
class Entry:
    id: str
    name: str
    version: str
    summary: str
    author: str
    url: str
    sha256: str
    size: int
    permissions: tuple[str, ...]
    api: int

    @property
    def usable(self) -> bool:
        """False: it needs a newer shuffy."""
        return self.api <= API


def _line(text: str) -> str:
    """One line without control characters, which could change what a terminal shows."""
    return "".join(c for c in " ".join(text.split()) if c.isprintable())[:200]


def _entry(data: dict) -> Entry:
    """Raises ValueError, KeyError or TypeError if anything is missing or wrong."""
    def get(field, kind, right=lambda value: True):
        value = data[field]
        if type(value) is not kind or not right(value):
            raise ValueError(f"{field} is wrong")
        return value

    api = get("api", int, lambda n: n >= 1)
    return Entry(
        id=get("id", str, lambda t: is_id(t) and not t.startswith("shuffy.")), name=get("name", str, is_name),
        version=get("version", str, is_version), summary=_line(get("summary", str)), author=_line(get("author", str)),
        url=get("url", str, _allowed), sha256=get("sha256", str, re.compile("[0-9a-f]{64}").fullmatch),
        size=get("size", int, lambda n: 0 < n <= MAX_DOWNLOAD), api=api,
        # a newer shuffy may know more permissions than this one
        permissions=tuple(get("permissions", list, lambda ps: all(
            isinstance(p, str) and (p in PERMISSIONS or api > API) for p in ps))))


def load_catalog(where: str | None = None) -> list[Entry]:
    """`where`: address or file. One wrong entry is left out and does not empty the list."""
    where = where or os.environ.get("SHUFFY_CATALOG") or CATALOG
    if "://" in where:
        with tempfile.TemporaryDirectory(prefix="shuffy-") as folder:
            try:
                download(where, Path(folder) / "index.json", MAX_CATALOG)
            except NotThere:
                raise FetchError(f"There is no app list at {_line(where)}") from None
            data = (Path(folder) / "index.json").read_bytes()
    else:
        try:
            data = Path(where).read_bytes()
        except OSError:
            raise FetchError(f"The app list {_line(where)} cannot be read") from None
    try:
        data = json.loads(data)
        version, apps = data["version"], data["apps"]
    except (ValueError, KeyError, TypeError, RecursionError):
        raise FetchError("The app list is damaged") from None
    if version != 1:
        raise FetchError("The app list needs a newer shuffy")
    if not isinstance(apps, list):
        raise FetchError("The app list is damaged")
    entries: dict[str, Entry] = {}
    for number, app in enumerate(apps, 1):
        try:
            entry = _entry(app)
            if entry.id in entries:
                raise ValueError(f"{entry.id} is there twice")
            entries[entry.id] = entry
        except (ValueError, KeyError, TypeError) as exc:
            log.warning("app list: entry %d left out: %s", number, exc)
    return list(entries.values())


# -- Python packages -------------------------------------------------------------------------
def get_packages(requires: tuple[str, ...], into: Path):
    """Put these packages, and what they need, into the new folder `into`.

    Only ready-built ones: building a package would run a stranger's program right here.
    """
    if not requires:
        return
    into = Path(into)
    into.mkdir()
    into.chmod(0o755)
    try:
        # -I: Python must not take a pip.py from the current folder or from PYTHONPATH for pip
        pip = subprocess.run(
            [sys.executable, "-I", "-m", PIP, "install", "--isolated", "--only-binary", ":all:", "--target", str(into),
             "--no-input", "--no-cache-dir", "--retries", "2", "--disable-pip-version-check", "--progress-bar", "off",
             *PIP_SOURCE, "--", *requires],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=into,
            text=True, errors="replace", umask=0o022)
        if pip.returncode:
            log.warning("pip failed:\n%s", pip.stdout)
            raise FetchError(_why(pip.stdout))
    except BaseException as exc:
        shutil.rmtree(into, ignore_errors=True)
        if isinstance(exc, OSError):
            raise _disk_error(exc) from None
        raise


def _why(output: str) -> str:
    if f"No module named {PIP}" in output:
        return "This app needs Python packages, but pip is missing: sudo apt install python3-pip"
    if "No space left on device" in output:
        return "The disk is full"
    if re.search(r"Retry\(total=0|Max retries|ReadTimeoutError", output):
        return "No connection to the Python packages"
    if m := re.search(r"No matching distribution found for ([^\s;]+)", output):
        return f'This app needs "{_line(m[1])}", which is not available ready-built for this computer'
    return "The Python packages of this app could not be installed"
