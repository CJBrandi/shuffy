"""The simulator: the real core, with a web page in place of the screen and the controls."""

import logging
import shutil
import signal
import stat
import sys
import tempfile
import time
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path

from ..core.app_service import AppService
from ..core.command import CommandServer, command_path
from ..core.controls import Input, KnobControls
from ..core.core import Core
from ..core.runner import ProcessRunner
from ..core.settings import Settings
from ..installer import Installer
from ..manifest import Manifest, ManifestError, load_manifest
from ..store import Store, default_root
from .pretend import pretend_services
from .server import SimServer

APPS = Path(__file__).resolve().parents[2] / "apps"     # shuffy's own apps, in this repository
LOOK_S = 1.0        # how often the app folders are looked at for changes
WATCHED = {".py", ".toml", ".png", ".jpg", ".jpeg", ".gif", ".bmp"}     # and programs


def is_own(app: Manifest) -> bool:
    """Its place decides, not its id: anybody can write any id."""
    return app.folder.resolve().parent == APPS


class SimControls:
    """The knob on the web page, timed by the same code as the real one. Named inputs can be pushed too."""

    def __init__(self):
        self._knob = KnobControls(start_pressed=False, now=time.monotonic())
        self.on_push: Callable[[], None] = lambda: None
        self._waiting: list[Input] = []
        self._lock = threading.Lock()

    def push(self, event: Input):
        """May be called from any thread."""
        with self._lock:
            self._waiting.append(event)
        self.on_push()

    def knob(self, what: str, value: int | bool):
        """("pressed", True or False) or ("steps", number). May be called from any thread."""
        with self._lock:
            if what == "pressed":
                self._knob.button(value, at=time.monotonic())
            else:
                self._knob.turned(value)
        self.on_push()

    @property
    def multi(self) -> bool:
        return self._knob.multi

    @multi.setter
    def multi(self, on: bool):
        self._knob.multi = on

    def filenos(self) -> list[int]:
        return []

    def poll(self, now: float) -> list[Input]:
        with self._lock:
            out, self._waiting = self._waiting, []
            return out + self._knob.poll(now)

    def next_wakeup(self, now: float) -> float | None:
        with self._lock:
            return self._knob.next_wakeup(now)

    def held(self, now: float) -> float:
        with self._lock:
            return self._knob.held(now)


def _state(folder: Path) -> dict:
    """What the files look like now. Different means something was edited.

    Only what a developer edits counts: an app may write into its own folder, and must not
    be started again for that.
    """
    out = {}
    for path in folder.rglob("*"):
        parts = path.relative_to(folder).parts
        if "__pycache__" in parts or any(p.startswith(".") for p in parts):
            continue
        try:
            info = path.stat()
        except OSError:
            continue        # gone again
        if stat.S_ISREG(info.st_mode) and (path.suffix.lower() in WATCHED or info.st_mode & stat.S_IXUSR):
            out[path] = (info.st_mtime_ns, info.st_size)
    return out


class _Watcher(threading.Thread):
    """Notices edits. An edit counts once the folder has stayed the same for one look."""

    def __init__(self, folders: list[Path], changed: Callable[[], None]):
        super().__init__(daemon=True)
        self._states = {f: _state(f) for f in folders}
        self._changed = changed
        self._edited: set[Path] = set()
        self._lock = threading.Lock()

    def run(self):
        moving = {}
        while True:
            time.sleep(LOOK_S / 2)
            for folder, old in self._states.items():
                new = _state(folder)
                if new == old:
                    moving.pop(folder, None)
                elif moving.get(folder) == new:
                    self._states[folder] = new
                    with self._lock:
                        self._edited.add(folder)
                    self._changed()
                else:
                    moving[folder] = new

    def edited(self) -> set[Path]:
        with self._lock:
            out, self._edited = self._edited, set()
        return out


def simulate(edited: list[Manifest], port: int, browser: bool, installed: bool = False) -> int:
    """Run until Ctrl+C or power off. `edited`: apps in folders where they may change. `installed`: also those."""
    logging.basicConfig(level=logging.INFO, format="shuffy: %(message)s", stream=sys.stderr)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))       # so that the app is stopped too
    controls = SimControls()
    server = SimServer(controls.push, port, knob=controls.knob)

    def line(text: str):
        print(text, flush=True)
        server.log(text)

    saved = Path.home() / ".cache" / "shuffy-sim"
    (saved / "files" / "music").mkdir(parents=True, exist_ok=True)      # the shared folder: put files here to try them
    runner = ProcessRunner(saved, on_line=line, files=saved / "files")
    settings = Settings(saved / "device")       # no app can have this folder: their ids have a dot
    store = Store(default_root())

    def with_installed(apps: list[Manifest]) -> list[Manifest]:
        ids = {a.id for a in apps}
        return apps + [a.manifest for a in store.apps() if installed and a.manifest.id not in ids]

    app_service = AppService(Installer(store, APPS, saved))
    folders = {a.folder for a in edited}
    apps = with_installed(edited)
    short = Path(tempfile.mkdtemp(prefix="shf", dir="/tmp"))    # Mac allows only 104 bytes for a socket path
    core = commands = None
    try:
        core = Core(show=server.show, controls=controls, runner=runner, apps=apps, socket_path=short / "app.sock",
                    poweroff=lambda: line("shuffy is off"), boot=apps[0].id if len(apps) == 1 else settings.start_app,
                    services=[*pretend_services(settings, lambda: apps), app_service], own=is_own)
        controls.on_push = core.wake

        def reload() -> list[Manifest]:
            apps[:] = with_installed([a for a in core.apps if a.folder in folders])
            return apps

        commands = CommandServer(command_path(store.root), core, runner, reload)
        app_service.installer.changed = commands.tell
        try:
            commands.start()
        except OSError as exc:
            line(f"shuffy install, run and logs cannot reach this simulator: {exc}")
        watcher = _Watcher(list(folders), core.wake)
        watcher.start()
        server.start()
        print(f"shuffy is running at {server.url}   (Ctrl+C to stop)", flush=True)
        if browser:
            webbrowser.open(server.url)
        while not core.off:
            core.step()
            for folder in watcher.edited():
                _restart(core, folder, line)
        time.sleep(0.3)         # let the page show the last picture
    except KeyboardInterrupt:
        pass
    finally:
        if commands:
            commands.stop()
        if core:
            try:
                core.close()
            except KeyboardInterrupt:       # pressed again: the app was stopped at once
                pass
        server.stop()
        shutil.rmtree(short, ignore_errors=True)
    return 0


def _restart(core: Core, folder: Path, line: Callable[[str], None]):
    """Load an edited app again, and start it if it was running or is the only one."""
    old = next(a for a in core.apps if a.folder == folder)
    try:
        app = load_manifest(folder)
    except ManifestError as exc:
        line(str(exc))
        return
    if any(a.id == app.id for a in core.apps if a is not old):
        line(f"another app already has the id {app.id}")
        return
    core.replace(old.id, app)
    if len(core.apps) == 1 or (core.front and core.front.id == old.id):
        line(f"--- {app.name} was changed, starting it again")
        core.launch(app.id)
