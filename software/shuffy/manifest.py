"""Reads and checks shuffy.toml, the file that describes an app."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

API = 1
PERMISSION_WORDS = {      # "It may: ..."
    "sound": "play sounds", "music": "control the music", "network": "use the internet",
    "wifi": "change the Wi-Fi", "bluetooth": "use Bluetooth", "files": "read your files",
    "files-write": "change your files",
}
PERMISSIONS = tuple(PERMISSION_WORDS)
FILE = "shuffy.toml"
NAME_LENGTH = 20
_ID = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")
_VERSION = re.compile(r"[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}")
_MAX_BYTES = 100_000        # of the whole file
# a Python package and its versions, and nothing else that pip would understand: no options, links or paths
_LIMIT = r" *(==|!=|<=|>=|~=|<|>) *[A-Za-z0-9.*+!_-]+"
_PACKAGE = re.compile(rf"[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?(\[[A-Za-z0-9._,-]+\])?({_LIMIT}( *,{_LIMIT})*)?")


class ManifestError(ValueError):
    """Something in shuffy.toml is missing or wrong. The text says what, for the app's author."""


@dataclass(frozen=True)
class Manifest:
    id: str
    name: str
    version: str
    api: int
    run: str
    permissions: tuple[str, ...]
    requires: tuple[str, ...]
    folder: Path
    icon: str | None = None     # a picture, 24x24
    packages: Path | None = None    # Python packages of an installed app. Only the store sets it


def is_id(text: str) -> bool:
    return len(text) <= 100 and _ID.fullmatch(text) is not None


def is_name(text: str) -> bool:
    return bool(text.strip()) and len(text) <= NAME_LENGTH and text.isprintable()


def is_version(text: str) -> bool:
    return _VERSION.fullmatch(text) is not None


def choose(name: str, apps: list, nothing: str):
    """The app with this id, last part of the id, or name. ValueError, for the user, if it is not exactly one."""
    word = name.casefold()
    fits = [a for a in apps if a.id == word] or [
        a for a in apps if word in (a.id.rsplit(".", 1)[-1], a.name.casefold())]
    if len(fits) > 1:
        raise ValueError(f"There are several, name one of these: {', '.join(a.id for a in fits)}")
    if not fits:
        raise ValueError(nothing)
    return fits[0]


def _text(data: dict, field: str) -> str:
    if field not in data:
        raise ManifestError(f"{FILE}: {field} is missing")
    if not isinstance(data[field], str):
        raise ManifestError(f"{FILE}: {field} must be text in quotes")
    return data[field]


def _texts(data: dict, field: str) -> tuple[str, ...]:
    value = data.get(field, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ManifestError(f"{FILE}: {field} must be a list of texts, like [\"one\", \"two\"]")
    return tuple(value)


def _file(folder: Path, data: dict, field: str) -> str:
    name = _text(data, field)
    if len(name) > 255 or not name.isprintable():       # the system would refuse to look for it
        raise ManifestError(f"{FILE}: {field}: {name[:60]!r} is no name for a file")
    target = (folder / name).resolve()
    if Path(name).is_absolute() or not target.is_relative_to(folder.resolve()):
        raise ManifestError(f"{FILE}: {field} must be a file inside the app folder, not {name!r}")
    if not target.is_file():
        raise ManifestError(f"{FILE}: {field}: there is no file {name!r} in the app folder")
    return name


def load_manifest(folder: Path) -> Manifest:
    folder = Path(folder)
    try:
        with (folder / FILE).open("rb") as file:
            text = file.read(_MAX_BYTES + 1)
        if len(text) > _MAX_BYTES:
            raise ValueError("it is too big")
        data = tomllib.loads(text.decode("utf-8"))
    except FileNotFoundError:
        raise ManifestError(f"no {FILE} in {folder}") from None
    except OSError as exc:
        raise ManifestError(f"{FILE} cannot be read: {exc.strerror}") from None
    except (ValueError, RecursionError) as exc:     # broken TOML and broken UTF-8
        raise ManifestError(f"{FILE} cannot be read: {exc}") from None

    app_id = _text(data, "id")
    if not is_id(app_id):
        raise ManifestError(f"{FILE}: id must look like io.github.yourname.app (small letters, digits, dots, -)")
    name = _text(data, "name")
    if not is_name(name):
        raise ManifestError(f"{FILE}: name must have 1 to {NAME_LENGTH} characters, on one line")
    version = _text(data, "version")
    if not is_version(version):
        raise ManifestError(f"{FILE}: version must look like 1.0.0")
    api = data.get("api")
    if type(api) is int and api > API:
        raise ManifestError(f"{FILE}: this app needs a newer shuffy (api {api})")
    if type(api) is not int or api != API:
        raise ManifestError(f"{FILE}: api must be {API}")
    permissions = _texts(data, "permissions")
    for p in permissions:
        if p not in PERMISSIONS:
            raise ManifestError(f"{FILE}: permissions: unknown {p!r}, choose from {', '.join(PERMISSIONS)}")
    requires = _texts(data, "requires")
    for r in requires:
        if not _PACKAGE.fullmatch(r):
            raise ManifestError(f"{FILE}: requires: {r!r} is not a package name like \"requests\" or \"requests>=2.31\"")
    return Manifest(id=app_id, name=name, version=version, api=api, run=_file(folder, data, "run"),
                    permissions=permissions, requires=requires, folder=folder,
                    icon=_file(folder, data, "icon") if "icon" in data else None)
