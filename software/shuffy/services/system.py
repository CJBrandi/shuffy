"""The device itself: its name, the app it starts with, what is on it."""

import json
import logging
import platform
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

from .. import config, version
from ..core.services import Call, Service, ServiceError, arg
from ..core.settings import NAME_LENGTH, Settings, host_name
from ..fetch import FetchError, NotThere, download
from ..installer import number
from ..manifest import Manifest, is_version

log = logging.getLogger("shuffy")

HOSTNAME = "org.freedesktop.hostname1"
OS_RELEASE = Path("/etc/os-release")
RELEASES = "https://api.github.com/repos/CJBrandi/shuffy/releases/latest"


def _free(path: Path) -> str:
    try:
        free = shutil.disk_usage(path if path.exists() else "/").free
    except OSError:
        return "unknown"
    return f"{free // 10**9} GB free" if free >= 10**9 else f"{free // 10**6} MB free"


def look_for_update() -> str:
    """For the screen: up to 5 lines of 21 letters."""
    try:
        with tempfile.TemporaryDirectory() as place:
            download(RELEASES, Path(place) / "answer", 1_000_000)
            tag = json.loads((Path(place) / "answer").read_text(encoding="utf-8"))["tag_name"].removeprefix("v")
        if not is_version(tag):
            raise ValueError(tag)
        here = version()
        if is_version(here) and number(tag) <= number(here):
            return f"This is the newest:\n{here}"
        return f"{tag} is out.\nOver SSH, type:\nsudo shuffy update\n--shuffy"
    except NotThere:
        return "There is no release\nyet."
    except (FetchError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log.info("no answer about updates: %s", exc)
        return "No answer.\nIs Wi-Fi connected?"


class SystemService(Service):
    name = "system"

    def __init__(self, settings: Settings, apps: Callable[[], list[Manifest]], bus=None):
        super().__init__()
        self._settings, self._apps, self._bus = settings, apps, bus
        self.calls = {"apps": Call(lambda args: [{"id": i, "name": n} for i, n in self._names().items()], own=True),
                      "start_app": Call(self._start_app, own=True), "rename": Call(self._rename, own=True),
                      "about": Call(self._about, own=True), "check_update": Call(self._check_update, own=True)}

    def _names(self) -> dict[str, str]:
        return {a.id: a.name for a in sorted(self._apps(), key=lambda a: a.name.casefold()) if a.id != "shuffy.settings"}

    def _start_app(self, args: dict):
        app_id = arg(args, "id", str, None)
        if app_id is not None and app_id not in self._names():
            raise ServiceError("That app is gone")
        try:
            self._settings.start_app = app_id
        except OSError:
            raise ServiceError("Could not save the start app. Check the SD card.") from None
        self.changed()

    def _rename(self, args: dict):
        name = arg(args, "name", str).strip()
        if not 1 <= len(name) <= NAME_LENGTH or not name.isprintable():
            raise ServiceError(f"A name has 1 to {NAME_LENGTH} characters")
        try:
            self._settings.device_name = name
        except OSError:
            raise ServiceError("Could not save the name. Check the SD card.") from None
        self.changed()
        self._name_in_network(host_name(name))

    def _name_in_network(self, host: str):
        try:
            for method in ("SetStaticHostname", "SetHostname"):     # for good, and now
                self._bus.call(HOSTNAME, "/org/freedesktop/hostname1", HOSTNAME, method, "sb", (host, False))
        except Exception as exc:        # shuffy has its name all the same
            log.warning("the name is not known in the network: %s", exc)

    def _about(self, args: dict) -> dict:
        return {"version": version(), "system": self._system(), "storage": _free(Path(config.MUSIC_DIR))}

    def _system(self) -> str:
        try:
            for line in OS_RELEASE.read_text(encoding="utf-8").splitlines():
                if line.startswith("PRETTY_NAME="):
                    return line.partition("=")[2].strip("\"'")
        except OSError:
            pass
        return platform.system()

    def _check_update(self, args: dict) -> str:
        return look_for_update()

    def state(self) -> dict:
        start, name = self._settings.start_app, self._settings.device_name
        return {"name": name, "host": host_name(name), "start_app": start, "start_name": self._names().get(start, "Menu")}
