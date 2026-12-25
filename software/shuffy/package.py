"""An app as one file: a zip of its folder.

unpack() reads files from strangers. It writes nothing outside the folder it is given,
runs nothing, and leaves nothing behind if anything is wrong with the file.
"""

import io
import os
import re
import shutil
import stat
import struct
import unicodedata
import zipfile
import zlib
from pathlib import Path, PurePosixPath

from .manifest import FILE, Manifest, ManifestError, load_manifest

MAX_DOWNLOAD = 50_000_000
MAX_UNPACKED = 200_000_000
MAX_FILES = 5000
MAX_NAME, MAX_DEPTH = 255, 20       # bytes of one name with its folders, and folders inside each other
MAX_TABLE = 3_000_000       # bytes of the zip's table of contents
_BLOCK = 1 << 16


class PackageError(ValueError):
    """Something is wrong with an app's folder or file. The text is one line, for the user."""


def _check_names(names: list[str]):
    """`names`: files, with / between folders."""
    if len(names) > MAX_FILES:
        raise PackageError(f"too many files: at most {MAX_FILES} are allowed")
    files, folders = set(), set()
    for name in names:
        if len(name) > MAX_NAME or name.count("/") > MAX_DEPTH:     # first: what follows needs memory for every folder
            raise PackageError(f"file name not allowed, it is too long: {name[:60]!r}...")
        parts = name.split("/")
        if any(p in ("", ".", "..") for p in parts) or not name.isprintable() or "\\" in name or ":" in name:
            raise PackageError(f"file name not allowed: {name!r}")
        if len(name.encode()) > MAX_NAME:
            raise PackageError(f"file name not allowed, it is too long: {name[:60]!r}...")
        # Mac and Windows take names for the same that Linux keeps apart
        plain = unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())
        above = {str(p) for p in PurePosixPath(plain).parents}
        if plain in files or plain in folders or above & files:
            raise PackageError(f"the name {name!r} is there twice")
        files.add(plain)
        folders |= above


def _manifest(folder: Path) -> Manifest:
    try:
        return load_manifest(folder)
    except ManifestError as exc:
        raise PackageError(" ".join(str(exc).split())) from None


# -- folder to file ------------------------------------------------------------------
def pack(folder: Path) -> bytes:
    """The same folder always gives the same bytes."""
    folder = Path(folder)
    manifest = _manifest(folder)
    program, made_before = manifest.run, re.compile(re.escape(manifest.id.rsplit(".", 1)[-1]) + r"-\d+\.\d+\.\d+\.zip")
    paths = {}
    for path in folder.rglob("*"):
        name = path.relative_to(folder).as_posix()
        if any(p.startswith(".") or p == "__pycache__" for p in name.split("/")) or made_before.fullmatch(name):
            continue
        if path.is_symlink():
            raise PackageError(f"{name} is a link, which an app may not contain")
        if path.is_file():
            paths[name] = path
        elif not path.is_dir():
            raise PackageError(f"{name} is not an ordinary file")
        elif not os.access(path, os.R_OK | os.X_OK):
            raise PackageError(f"{name} cannot be read")
    _check_names(list(paths))
    out, size = io.BytesIO(), 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(paths):
            try:
                data = paths[name].read_bytes()
            except OSError as exc:
                raise PackageError(f"{name} cannot be read: {exc.strerror}") from None
            size += len(data)
            if size > MAX_UNPACKED:
                raise PackageError(f"too big: at most {MAX_UNPACKED // 1_000_000} MB are allowed")
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3      # Unix, so that the permissions count
            runs = paths[name].stat().st_mode & 0o111 or (name == program and not name.endswith(".py"))
            info.external_attr = (stat.S_IFREG | (0o755 if runs else 0o644)) << 16
            z.writestr(info, data)
    if out.tell() > MAX_DOWNLOAD:
        raise PackageError(f"too big: at most {MAX_DOWNLOAD // 1_000_000} MB are allowed when packed")
    return out.getvalue()


# -- file to folder ------------------------------------------------------------------
def unpack(file: Path, into: Path) -> Manifest:
    """`into` must not exist yet. Raises PackageError, or OSError if the disk is full."""
    into = Path(into)
    into.mkdir()
    try:
        _check_table(Path(file))
        with zipfile.ZipFile(file) as z:
            _unpack(z, into)
        into.chmod(0o755)
        manifest = _manifest(into)
        if not manifest.run.endswith(".py"):
            (into / manifest.run).chmod(0o755)
        return manifest
    except (zipfile.BadZipFile, zlib.error, EOFError, struct.error, NotImplementedError, UnicodeDecodeError):
        shutil.rmtree(into)
        raise PackageError("the file is damaged, or not an app") from None
    except BaseException:
        shutil.rmtree(into)
        raise


def _check_table(file: Path):
    """Python reads the whole table of contents at once. A hostile one would fill the memory."""
    with file.open("rb") as f:
        f.seek(max(0, file.stat().st_size - 65557))     # where the end record can be
        tail = f.read()
    at = tail.rfind(b"PK\x05\x06")
    if at < 0 or len(tail) - at < 22:
        raise zipfile.BadZipFile
    if struct.unpack_from("<I", tail, at + 12)[0] > MAX_TABLE or b"PK\x06\x07" in tail[max(0, at - 20):at]:
        raise PackageError(f"too many files: at most {MAX_FILES} are allowed")


def _unpack(z: zipfile.ZipFile, into: Path):
    entries = [i for i in z.infolist() if not i.is_dir()]
    if len(z.infolist()) > 2 * MAX_FILES:
        raise PackageError(f"too many files: at most {MAX_FILES} are allowed")
    _check_names([i.filename for i in entries])
    names = {i.filename for i in entries}
    top = ""
    if FILE not in names:       # GitHub puts everything into one folder
        top = next(iter(names), "").split("/")[0] + "/"
        if top + FILE not in names or not all(n.startswith(top) for n in names):
            raise PackageError(f"no {FILE} in this file, so it is not an app")
    left = MAX_UNPACKED
    for info in entries:
        mode = info.external_attr >> 16
        if stat.S_IFMT(mode) not in (0, stat.S_IFREG):
            raise PackageError(f"{info.filename} is not an ordinary file")
        if info.flag_bits & 1:
            raise PackageError("the file is locked with a password")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise PackageError("the file is compressed in a way shuffy does not know")
        path = into / info.filename.removeprefix(top)
        path.parent.mkdir(parents=True, exist_ok=True)
        with z.open(info) as source, path.open("xb") as target:
            while block := source.read(_BLOCK):
                left -= len(block)      # what really comes out, whatever the table says
                if left < 0:
                    raise PackageError(f"too big: at most {MAX_UNPACKED // 1_000_000} MB are allowed")
                target.write(block)
        path.chmod(0o755 if mode & 0o111 else 0o644)
    for folder in into.rglob("*"):
        if folder.is_dir():
            folder.chmod(0o755)
