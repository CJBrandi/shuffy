"""Installs, updates and removes apps. The commands and the Apps screen both use this.

Two steps, so that a person can decide in between: look() downloads and checks an app
without changing anything, install() puts it in.
"""

import errno
import os
import shutil
import tempfile
import weakref
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .fetch import Entry, FetchError, download, get_packages, github_zip, load_catalog
from .manifest import Manifest, choose, load_manifest
from .package import MAX_DOWNLOAD, PackageError, pack, unpack
from .store import Busy, Installed, Store, own_apps

WORK = Path("/var/tmp")     # not /tmp, which is in the memory on a Pi


class InstallError(Exception):
    """The text is one line, for the user."""


def problem(exc: Exception) -> str:
    """One line for the user, for everything that look(), install() and remove() can raise."""
    if isinstance(exc, PermissionError):
        return "No right to change the installed apps. Run it with sudo"
    if isinstance(exc, OSError):
        full = exc.errno in (errno.ENOSPC, errno.EDQUOT)
        return "The disk is full" if full else f"It did not work: {exc.strerror or type(exc).__name__}"
    return str(exc)


EXPECTED = (InstallError, FetchError, PackageError, Busy, OSError)      # what problem() has words for


class _Place:
    """A folder for work, deleted when nobody needs this object any more."""

    def __init__(self):
        self.path = Path(tempfile.mkdtemp(prefix="shuffy-", dir=WORK if WORK.is_dir() else None))
        weakref.finalize(self, shutil.rmtree, self.path, True)


@dataclass(frozen=True)
class Offer:
    """A checked app that could be installed now."""
    manifest: Manifest
    source: str
    old: Installed | None
    left: str | None        # not installed, but an app from there had this id, and what it saved is still here
    _place: _Place = field(repr=False, compare=False)

    @property
    def new_permissions(self) -> tuple[str, ...]:
        """Those that the installed version does not have."""
        return tuple(p for p in self.manifest.permissions if not self.old or p not in self.old.manifest.permissions)

    @property
    def before(self) -> str | None:
        """Where the last app with this id came from."""
        return self.old.source if self.old else self.left

    @property
    def takes_over(self) -> bool:
        """It has the id of an app from somewhere else, and would get what that one saved."""
        return self.before is not None and self.before != self.source

    @property
    def checked(self) -> bool:
        return self.source == "catalog"


def number(version: str) -> tuple[int, ...]:
    """To compare versions: 1.10.0 is newer than 1.9.0."""
    return tuple(int(n) for n in version.split("."))


def _choose(name: str, apps: list, nothing: str):
    try:
        return choose(name, apps, nothing)
    except ValueError as exc:
        raise InstallError(str(exc)) from None


class Installer:
    def __init__(self, store: Store, system: Path, data: Path, catalog: str | None = None):
        """`system`: folder with shuffy's own apps. `data`: where apps save, a folder for each id."""
        self.store, self.system, self.data, self.catalog = store, Path(system), Path(data), catalog
        self.changed: Callable[[], None] = lambda: None     # called after each change. Waits until a removed app has ended

    # -- what there is ------------------------------------------------------------------------
    def _own(self) -> list[Installed]:
        return [Installed(m, "system") for m in own_apps(self.system)]

    def installed(self) -> list[Installed]:
        """All apps, also shuffy's own, which have the source "system"."""
        own = self._own()
        ids = {a.manifest.id for a in own}
        return own + [a for a in self.store.apps() if a.manifest.id not in ids]

    def find(self, name: str) -> Installed:
        apps = self.installed()
        manifest = _choose(name, [a.manifest for a in apps], f"{_short(name)} is not installed")
        return next(a for a in apps if a.manifest is manifest)

    # -- look ------------------------------------------------------------------------------------
    def look(self, what: str, progress: Callable[[int], None] = lambda done: None) -> Offer:
        """`what`: a folder, a file, a link, or a name in the app list. progress() gets the bytes so far."""
        path = _path(what)
        if path:
            return self._from_disk(path)
        if link := github_zip(what):
            return self._from_link(link, progress)
        if "://" in what:
            return self._from_link(what, progress)
        if "/" in what or what.endswith(".zip"):
            raise InstallError(f"There is no file or folder {_short(what)}")
        apps = load_catalog(self.catalog)
        return self.look_at(_choose(what, apps, f"There is no app {_short(what)} in the app list"), progress)

    def _from_disk(self, path: Path) -> Offer:
        place = _Place()
        if not os.access(path, os.R_OK):
            raise InstallError(f"{path} cannot be read")
        if path.is_dir():       # packing it first checks the same things as for everybody else's
            path, folder = place.path / "app.zip", path
            path.write_bytes(pack(folder))
        return self._offer(place, path, "file")

    def _from_link(self, link: str, progress) -> Offer:
        place = _Place()
        download(link, place.path / "app.zip", MAX_DOWNLOAD, progress=progress)
        return self._offer(place, place.path / "app.zip", link)

    def look_at(self, entry: Entry, progress: Callable[[int], None] = lambda done: None) -> Offer:
        """The same for an entry of the app list."""
        if not entry.usable:
            raise InstallError(f"{entry.name} needs a newer shuffy")
        place = _Place()
        download(entry.url, place.path / "app.zip", entry.size, entry.sha256, progress)
        offer = self._offer(place, place.path / "app.zip", "catalog")
        m = offer.manifest
        if (m.id, m.name, m.version, set(m.permissions)) != (entry.id, entry.name, entry.version, set(entry.permissions)):
            raise InstallError(f"{entry.name} is not what the app list says, so it was refused")
        return offer

    def _offer(self, place: _Place, file: Path, source: str) -> Offer:
        manifest = unpack(file, place.path / "app")
        self._not_own(manifest.id)
        old = self.store.get(manifest.id)
        return Offer(manifest, source, old, None if old else self.left(manifest.id), place)

    def left(self, app_id: str) -> str | None:
        """Where the removed app came from that saved something under this id."""
        return self.store.source_of(app_id) if self.saved(app_id) else None

    def _not_own(self, app_id: str):
        if app_id.startswith("shuffy.") or any(a.manifest.id == app_id for a in self._own()):
            raise InstallError(f"The id {app_id} belongs to shuffy itself")

    def updates(self, failed: Callable[[Installed, Exception], None] = lambda app, exc: None,
                only: Installed | None = None) -> list[Offer]:
        """Newer versions from where each app came from. Apps from a file have no such place."""
        offers, entries = [], None
        for app in [only] if only else self.store.apps():
            if app.source in ("file", "system"):
                continue
            try:
                if app.source != "catalog":
                    offer = self._from_link(app.source, lambda done: None)
                    if offer.manifest.id != app.manifest.id:
                        raise InstallError(f"There is another app at its address now: {offer.manifest.id}")
                else:
                    if entries is None:
                        entries = {e.id: e for e in load_catalog(self.catalog)}
                    entry = entries.get(app.manifest.id)
                    if entry is None:
                        raise InstallError("It is no longer in the app list")
                    if number(entry.version) <= number(app.manifest.version):
                        continue
                    offer = self.look_at(entry)
                if number(offer.manifest.version) > number(app.manifest.version):
                    offers.append(offer)
            except EXPECTED as exc:
                failed(app, exc)
        return offers

    # -- change ------------------------------------------------------------------------------------
    def install(self, offer: Offer) -> Installed:
        with self.store.changing():
            if self.store.get(offer.manifest.id) != offer.old:
                raise InstallError("Another install was faster. Please try again")
            place = self.store.new_place()
            _copy(offer.manifest.folder, place / "app")
            get_packages(offer.manifest.requires, place / "packages")
            app = self.store.switch(place, offer.source)
        self.changed()
        return app

    def remove(self, app_id: str, data: bool):
        """`data`: also delete what the app saved. For that it need not be installed any more."""
        self._not_own(app_id)
        if app_id not in self.store.ids():
            if data and self.store.source_of(app_id) is not None:
                return self.forget(app_id)
            raise InstallError(f"{_short(app_id)} is not installed")
        with self.store.changing():
            try:
                self.store.remove(app_id)
            except KeyError:
                raise InstallError(f"{app_id} is not installed") from None
        self.changed()      # an open app saves once more when it ends
        if data and self.saved(app_id):
            _delete(self.data / app_id)
        if not self.saved(app_id) and app_id not in self.store.ids():
            self.store.forget_source(app_id)        # nothing left to protect

    def forget(self, app_id: str):
        """Delete what a removed app saved."""
        self._not_own(app_id)
        if app_id in self.store.ids():
            raise InstallError(f"{app_id} is installed")
        if self.store.source_of(app_id) is None:
            raise InstallError(f"{_short(app_id)} is not installed, and nothing is known of it")
        with self.store.changing():
            if self.saved(app_id):
                _delete(self.data / app_id)
            self.store.forget_source(app_id)

    def saved(self, app_id: str) -> Path | None:
        """The folder with what this app saved, if there is anything."""
        folder = self.data / app_id
        return folder if folder.is_dir() and any(folder.iterdir()) else None


def _delete(folder: Path):
    """On the device it is a link to where systemd keeps it."""
    shutil.rmtree(folder.resolve())
    if folder.is_symlink():
        folder.unlink()


def _copy(folder: Path, to: Path):
    """Stops at the first error, for example a full disk. shutil.copytree would go on and collect them."""
    to.mkdir()
    to.chmod(0o755)
    for path in sorted(folder.rglob("*")):      # a folder comes before what is in it
        target = to / path.relative_to(folder)
        if path.is_dir():
            target.mkdir()
        else:
            shutil.copyfile(path, target)
        target.chmod(path.stat().st_mode & 0o777)


def _short(text: str) -> str:
    text = "".join(c for c in text if c.isprintable())
    return f'"{text[:60]}..."' if len(text) > 60 else f'"{text}"'


def _path(what: str) -> Path | None:
    try:
        return Path(what) if what and Path(what).exists() else None
    except (OSError, ValueError):       # too long for a file name, or with a zero byte
        return None
