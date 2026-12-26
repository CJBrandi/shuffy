"""The installed apps on the disk.

    <root>/apps/<id>           a link to the version that counts
    <root>/store/<random>/     one version:  app/   packages/   installed.json
    <root>/sources/<id>        where the app came from, kept with what it saved after it was removed
    <root>/lock

A new version gets a folder of its own, next to the old one. Moving the link is one step
that either happens or does not, so a power cut leaves the old version or the new one.
"""

import contextlib
import dataclasses
import fcntl
import json
import logging
import os
import re
import shutil
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from .manifest import Manifest, ManifestError, load_manifest

log = logging.getLogger("shuffy")

_ID = re.compile(r"[a-z0-9-][a-z0-9.-]*")       # no paths
DEVICE = Path("/etc/shuffy-device")     # this file exists on a real shuffy only (and in the emulator)
APPS_DATA = Path("/var/lib/shuffy-apps")    # what apps save, when they are locked in: systemd gives each one its folder
SYSTEMD = Path("/run/systemd/system")


class Busy(Exception):
    """Something else is installing or removing an app right now."""


@dataclass(frozen=True)
class Installed:
    manifest: Manifest
    source: str         # "catalog", a link, or "file"


def default_root() -> Path:
    if root := os.environ.get("SHUFFY_ROOT"):
        return Path(root)
    return Path("/var/lib/shuffy") if DEVICE.exists() else Path.home() / ".cache" / "shuffy-sim" / "installed"


def locked_in() -> bool:
    """Are apps locked in here? In the simulator and the emulator they are not."""
    return DEVICE.exists() and SYSTEMD.is_dir()


def own_apps(folder: Path) -> list[Manifest]:
    """The apps in this folder. A broken one is logged and left out."""
    apps: dict[str, Manifest] = {}
    for toml in sorted(Path(folder).glob("*/shuffy.toml")):
        try:
            app = load_manifest(toml.parent)
        except ManifestError as exc:
            log.warning("app %s left out: %s", toml.parent.name, exc)
            continue
        if app.id in apps:
            log.warning("app %s left out: %s has the same id", toml.parent.name, apps[app.id].folder.name)
        else:
            apps[app.id] = app
    return list(apps.values())


def find_apps(system: Path, store: "Store") -> list[Manifest]:
    """shuffy's own apps, then the installed ones. Those cannot replace one of shuffy's own."""
    own = own_apps(system)
    ids = {a.id for a in own}
    return own + [a.manifest for a in store.apps() if a.manifest.id not in ids]


class Store:
    def __init__(self, root: Path):
        self.root = Path(root).absolute()
        self._apps, self._store, self._sources = self.root / "apps", self.root / "store", self.root / "sources"

    # -- looking: always possible, also while something is being installed -----------------
    def apps(self) -> list[Installed]:
        """All that can be read, by id."""
        links = sorted(self._apps.iterdir()) if self._apps.is_dir() else []
        return [app for link in links if not link.name.startswith(".") and (app := self._load(link))]

    def ids(self) -> list[str]:
        """Also of those that cannot be read."""
        return sorted(link.name for link in self._apps.glob("[!.]*") if link.is_symlink()) if self._apps.is_dir() else []

    def get(self, app_id: str) -> Installed | None:
        link = self._link(app_id)
        return self._load(link) if link else None

    def source_of(self, app_id: str) -> str | None:
        """Where the app with this id came from, also if it was removed. None: unknown."""
        try:
            return (self._sources / app_id).read_text(encoding="utf-8") if _ID.fullmatch(app_id) else None
        except (OSError, ValueError):
            return None

    def forget_source(self, app_id: str):
        (self._sources / app_id).unlink(missing_ok=True)

    def _link(self, app_id: str) -> Path | None:
        link = self._apps / app_id
        return link if _ID.fullmatch(app_id) and link.is_symlink() else None

    def _load(self, link: Path) -> Installed | None:
        try:
            place = link.resolve(strict=True)       # once: the link may move at any time
            manifest = load_manifest(place / "app")
            source = json.loads((place / "installed.json").read_text(encoding="utf-8"))["source"]
            if manifest.id != link.name:
                raise ValueError(f"its id is {manifest.id}")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("installed app %s left out: %s", link.name, exc)
            return None
        packages = place / "packages"
        return Installed(dataclasses.replace(manifest, packages=packages if packages.is_dir() else None), str(source))

    # -- changing ----------------------------------------------------------------------------
    @contextlib.contextmanager
    def changing(self) -> Iterator[None]:
        """Only inside this may something be changed. Raises Busy, or PermissionError.

        First clears away what a power cut left, and versions that were replaced before.
        """
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / "lock").open("w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)    # ends with the program, however it ends
            except BlockingIOError:
                raise Busy("Another install is running") from None
            self._apps.mkdir(exist_ok=True)
            self._store.mkdir(exist_ok=True)
            self._sources.mkdir(exist_ok=True)
            self.clean()
            yield

    def clean(self):
        """Delete every version that no link points to."""
        used = set()
        for link in self._apps.iterdir():
            if link.name.startswith("."):
                link.unlink()
            elif link.is_symlink():
                used.add(Path(os.readlink(link)).name)
        for place in self._store.iterdir():
            if place.name not in used:
                shutil.rmtree(place)

    def new_place(self) -> Path:
        """An empty folder for one version. The app goes into app/, its Python packages into packages/."""
        place = Path(tempfile.mkdtemp(dir=self._store))
        place.chmod(0o755)
        return place

    def switch(self, place: Path, source: str) -> Installed:
        """From now on this version counts."""
        app_id = load_manifest(place / "app").id
        (place / "installed.json").write_text(json.dumps({"source": source}), encoding="utf-8")
        os.sync()       # all of it must be on the disk before the link says so
        new = self._apps / f".{place.name}"
        new.symlink_to(Path("..") / "store" / place.name)
        os.replace(new, self._apps / app_id)
        (self._sources / app_id).write_text(source, encoding="utf-8")
        os.sync()
        return self.get(app_id)

    def remove(self, app_id: str):
        """Its files stay until the next clean(), because the app may still be open."""
        link = self._link(app_id)
        if link is None:
            raise KeyError(app_id)
        link.unlink()
        os.sync()
