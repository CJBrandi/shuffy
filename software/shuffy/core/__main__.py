"""Runs the core on the real screen, knob and button: `python -m shuffy.core`.

shuffy.service starts it with --sandbox: then systemd locks the apps in (sandbox.py).

Failure rules, the same as in shuffy.app:
  - A missing display or encoder is logged, and shuffy runs without it: the button must
    always be able to switch it off.
  - Without the button there is no way to switch off, so then the program ends, and
    systemd starts it again.
  - GPIO24 (LATCH) is not touched here at all. The systemd shutdown hook drives it low.

Music, volume, Wi-Fi, Bluetooth and the device's settings are in shuffy/services. The sound needs
etc/asound-os.conf and etc/mpd-os.conf in place of today's two files; without them there is no sound
at all, never a loud one. A part of Linux that is missing makes its screen say so, nothing else.
"""

import argparse
import contextlib
import logging
import os
import queue
import signal
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .. import config, files, hw, sdnotify
from ..installer import Installer
from ..services import real_services
from ..store import APPS_DATA, Store, find_apps
from .app_service import AppService
from .command import CommandServer, command_path
from .controls import Input, KnobControls
from .core import Core
from .runner import ProcessRunner
from .sandbox import SandboxRunner
from .settings import Settings

log = logging.getLogger("shuffy")

LOOK_S = 0.015      # how often the button is read. Longer than its contacts chatter, so chatter is never seen as clicks
WATCHDOG_S = 5.0    # between two signs of life, and at most twice that; shuffy.service allows 20 s
APPS = Path(__file__).resolve().parents[2] / "apps"
DATA = Path("/var/lib/shuffy")      # what apps save goes into data/ there; apps/ belongs to the installer


class RealKnob(KnobControls):
    """The button on GPIO23 and the encoder.

    A thread reads the button all the time. lgpio could report changes instead, but its own
    thread then wakes 2000 times a second, and a change that got lost would leave the
    button "held" until shuffy switches off. The core stays asleep until something changed.
    What the reading costs was not measured on a Pi. The kernel's gpio-key overlay may do
    without it; that needs a change to config.txt and was not tried.
    """

    def __init__(self, pins, clock=time.monotonic):
        self._pins, self._clock = pins, clock
        self._pressed = pins.button_pressed()
        super().__init__(start_pressed=self._pressed, now=clock())
        self._events: queue.SimpleQueue = queue.SimpleQueue()       # from the threads to poll(), in order
        self.on_change: Callable[[], None] = lambda: None

    def start(self):
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        while self.look():
            time.sleep(LOOK_S)

    def look(self) -> bool:
        """Read the button once. False if it cannot be read any more."""
        try:
            pressed = self._pins.button_pressed()
        except Exception as exc:
            self._tell(exc)
            return False
        if pressed != self._pressed:
            self._pressed = pressed
            self._tell((pressed, self._clock()))
        return True

    def encoder_turned(self, steps: int):
        """Called from the encoder's thread."""
        self._tell(steps)

    def _tell(self, event):
        self._events.put(event)
        self.on_change()

    def poll(self, now: float) -> list[Input]:
        while True:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                return super().poll(now)
            if isinstance(event, Exception):
                raise event
            if isinstance(event, tuple):
                self.button(*event)
            else:
                self.turned(event)


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(prog="python -m shuffy.core", description="Shuffy OS on the real hardware.")
    parser.add_argument("--apps", type=Path, default=APPS, help="folder with the app folders (default: %(default)s)")
    parser.add_argument("--data", type=Path, default=Path(os.environ.get("STATE_DIRECTORY", "").split(":")[0] or DATA),
                        help="folder for installed apps and settings, and for what apps save (default: %(default)s)")
    parser.add_argument("--sandbox", action="store_true", help=f"lock apps in with systemd; what they save is in {APPS_DATA} then")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(message)s")

    pins = hw.Pins()
    knob = RealKnob(pins)
    try:
        surface = hw.OledSurface(pins.oled_pins())
    except Exception:
        log.exception("display not found: running without a screen")
        surface = hw.NullSurface()

    def poweroff():
        surface.keep_picture()      # "Powering off" stays until the power is cut
        hw.systemd_poweroff()

    stop = threading.Event()
    store = Store(args.data)
    saved = APPS_DATA if args.sandbox else args.data / "data"
    app_service = AppService(Installer(store, args.apps, saved))
    settings = Settings(args.data / "device")
    runner = (SandboxRunner if args.sandbox else ProcessRunner)(saved, on_line=lambda line: log.info("app: %s", line))
    if Path(config.SHARED_DIR).is_dir():
        runner.files = Path(config.SHARED_DIR)
    # beside the rest: with much music this takes a while
    threading.Thread(target=files.clean, args=(Path(config.SHARED_DIR), Path(config.MUSIC_DIR)), daemon=True).start()
    with tempfile.TemporaryDirectory(prefix="shuffy-") if not args.sandbox else contextlib.nullcontext("/run/shuffy") as folder:
        socket_path = Path(folder) / "app.sock"
        core = Core(show=surface.show_frame, controls=knob, apps=find_apps(args.apps, store), poweroff=poweroff,
                    runner=runner, socket_path=socket_path, services=[app_service, *real_services(settings, lambda: core.apps)],
                    own=lambda app: app.folder.resolve().parent == args.apps.resolve(),     # its place, not its id
                    boot=settings.start_app)
        if args.sandbox:
            socket_path.chmod(0o666)        # each app has another user. The core looks where a caller belongs
        commands = CommandServer(command_path(args.data), core, runner, lambda: find_apps(args.apps, store), group="shuffy" if args.sandbox else None)
        app_service.installer.changed = commands.tell
        try:
            try:
                commands.start()
            except OSError as exc:
                log.warning("the shuffy command cannot reach this shuffy: %s", exc)
            # systemd stops us with SIGTERM: the app in front then gets its moment to save
            signal.signal(signal.SIGTERM, lambda signum, frame: (stop.set(), core.wake()))
            knob.on_change = core.wake
            knob.start()
            try:
                hw.Encoder(on_turn=knob.encoder_turned)
            except Exception:
                log.exception("encoder not found: running without the dial")
            sdnotify.notify("READY=1")
            told = time.monotonic()
            while not (stop.is_set() or core.off):
                core.step(WATCHDOG_S)
                if time.monotonic() >= told + WATCHDOG_S:       # not at every picture of an app
                    told = time.monotonic()
                    sdnotify.notify("WATCHDOG=1")
        finally:
            commands.stop()
            core.close()


if __name__ == "__main__":
    main()
