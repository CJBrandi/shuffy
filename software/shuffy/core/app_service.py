"""Installing apps from the Apps screen. The work is done by Installer, here is only what the screen asks for."""

import logging

from ..fetch import Entry, load_catalog
from ..installer import EXPECTED, Installer, Offer, number, problem
from ..manifest import PERMISSION_WORDS
from .services import Call, Service, ServiceError, arg

log = logging.getLogger("shuffy")

PART = 50       # as many rows as a long menu fetches at once


class _Off(Exception):
    """shuffy goes off, so the download ends."""


def _words(permissions) -> list[str]:
    return [PERMISSION_WORDS.get(p, p) for p in permissions]


def _part(items: list, args: dict) -> tuple[list, dict]:
    first = arg(args, "first", int)
    if first < 0:
        raise ServiceError("shuffy cannot do that")
    return items[first:first + PART], {"total": len(items)}


class AppService(Service):
    name = "apps"

    def __init__(self, installer: Installer):
        super().__init__()
        self.installer = installer
        self._entries: list[Entry] = []         # the app list, as the user sees it
        self._offers: dict[str, Offer] = {}     # updates that were found
        self._state = {"busy": "", "step": "", "result": ""}
        self._off = False
        calls = {"catalog": self._catalog, "look": self._look_at, "install": self._install, "update": self._update,
                 "installed": self._installed, "updates": self._updates, "remove": self._remove}
        self.calls = {name: Call(lambda args, run=run: self._run(run, args), own=True) for name, run in calls.items()}

    def _run(self, call, args: dict):
        try:
            return call(args)
        except EXPECTED as exc:
            raise ServiceError(problem(exc)) from None

    def state(self) -> dict:
        """busy: name of the app that is being installed. result: how the last one ended."""
        return self._state

    def _tell(self, busy: str = "", step: str = "", result: str = ""):
        new = {"busy": busy, "step": step, "result": result}
        if new != self._state:
            self._state = new
            self.changed()

    def close(self):
        self._off = True

    # -- the app list -------------------------------------------------------------------------
    def _catalog(self, args: dict) -> dict:
        if arg(args, "first", int) == 0:
            self._entries = sorted(load_catalog(self.installer.catalog), key=lambda e: e.name.casefold())
        entries, out = _part(self._entries, args)
        have = {a.manifest.id: a.manifest.version for a in self.installer.store.apps()}
        return {**out, "items": [{"id": e.id, "name": e.name, "version": e.version, "installed": have.get(e.id),
                                  "usable": e.usable} for e in entries]}

    def _entry(self, args: dict) -> Entry:
        app_id = arg(args, "id", str)
        for e in self._entries:
            if e.id == app_id:
                return e
        raise ServiceError("It is no longer in the app list")

    def _look_at(self, args: dict) -> dict:
        e = self._entry(args)
        old = self.installer.store.get(e.id)
        return {"name": e.name, "version": e.version, "summary": e.summary, "author": e.author, "size": e.size,
                "takes": "installed" if old and old.source != "catalog" else "saved" if self._foreign(e.id) else "",
                "words": _words(e.permissions), "installed": old and old.manifest.version,
                "newer": old is not None and number(e.version) > number(old.manifest.version),
                "older": old is not None and number(e.version) < number(old.manifest.version),
                "new_words": _words(p for p in e.permissions if not old or p not in old.manifest.permissions)}

    def _foreign(self, app_id: str) -> bool:
        """Is something here that a removed app from somewhere else saved under this id?"""
        return self.installer.store.get(app_id) is None and self.installer.left(app_id) not in (None, "catalog")

    # -- installing -------------------------------------------------------------------------------
    def _install(self, args: dict):
        """From the app list. delete_saved: what a removed app from somewhere else saved under this id."""
        version, delete_saved = arg(args, "version", str), arg(args, "delete_saved", bool, False)
        entry = self._entry(args)
        if entry.version != version:
            raise ServiceError("The app list has changed. Please look at the app again")

        def progress(done: int):
            if self._off:
                raise _Off
            self._tell(entry.name, f"Downloading {100 * done // entry.size // 5 * 5}%")

        def work() -> str:
            offer = self.installer.look_at(entry, progress)
            if offer.old and offer.takes_over:
                raise ServiceError(f"{entry.name} is installed from somewhere else. Remove it first")
            if offer.takes_over:
                if not delete_saved:
                    raise ServiceError("Another app with this id saved something here. Please look at the app again")
                self.installer.remove(entry.id, data=True)
            self._tell(entry.name, "Installing")
            self.installer.install(offer)
            return f"{entry.name} is installed."
        return self._work(entry.name, "Downloading", work)

    def _update(self, args: dict) -> str:
        """Those that _updates() found. All of them in one go, so that it does not stop when the user leaves."""
        ids = arg(args, "ids", list)
        if not ids or not all(isinstance(i, str) and i in self._offers for i in ids):
            raise ServiceError("Please look for updates again")

        def work() -> str:
            count, lines = 0, []
            for app_id in ids:
                offer = self._offers.pop(app_id, None)
                if offer is None or self._off:
                    continue
                self._tell(offer.manifest.name, "Installing")
                try:
                    self.installer.install(offer)
                    count += 1
                except EXPECTED as exc:
                    lines.append(f"{offer.manifest.name}: {problem(exc)}")
            first = f"{count} app{'' if count == 1 else 's'} updated." if count else "Nothing was updated."
            return "\n".join([first, *lines])
        return self._work(self._offers[ids[0]].manifest.name, "Installing", work)

    def _work(self, name: str, step: str, work) -> str | None:
        """work() returns what to tell the user. It is kept for a screen that is opened later."""
        self._tell(name, step)
        text = "Something went wrong"
        try:
            text = work()
            return text
        except (ServiceError, *EXPECTED) as exc:
            text = str(exc) if isinstance(exc, ServiceError) else problem(exc)
            raise
        except _Off:
            log.info("install stopped, because shuffy goes off")
        finally:
            self._tell(result=text)

    def _updates(self, args: dict) -> dict:
        """With an id: only for this app."""
        app_id, failed = arg(args, "id", str, None), []
        self._offers = {}
        only = self.installer.store.get(app_id) if app_id is not None else None
        if app_id is not None and only is None:
            raise ServiceError("It is not installed")
        offers = self.installer.updates(lambda app, exc: failed.append(f"{app.manifest.name}: {problem(exc)}"), only)
        self._offers = {o.manifest.id: o for o in offers[:PART]}
        return {"items": [{"id": o.manifest.id, "name": o.manifest.name, "version": o.manifest.version,
                           "new_words": _words(o.new_permissions)} for o in self._offers.values()],
                "failed": failed[:PART]}

    # -- installed ones ---------------------------------------------------------------------------------
    def _installed(self, args: dict) -> dict:
        apps = sorted(self.installer.store.apps(), key=lambda a: a.manifest.name.casefold())
        apps, out = _part(apps, args)
        return {**out, "items": [{"id": a.manifest.id, "name": a.manifest.name, "version": a.manifest.version,
                                  "source": a.source, "saved": self.installer.saved(a.manifest.id) is not None}
                                 for a in apps]}

    def _remove(self, args: dict):
        self.installer.remove(arg(args, "id", str), arg(args, "data", bool))
