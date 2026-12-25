"""Runs the core on the real screen, knob and button: `python -m shuffy.core`.

Meant for shuffy.service, in place of `shuffy.app`. Nothing starts it by itself yet.

Failure rules, the same as in shuffy.app:
  - A missing display or encoder is logged, and shuffy runs without it: the button must
    always be able to switch it off.
  - Without the button there is no way to switch off, so then the program ends, and
    systemd starts it again.
  - GPIO24 (LATCH) is not touched here at all. The systemd shutdown hook drives it low.

There are no real services for music, volume and radios yet, so Music and Settings open
but cannot do anything here.

Apps run as ordinary processes of the same user, which is root in shuffy.service. There is
no sandbox yet: only start apps you trust.
"""

import argparse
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

from .. import hw, sdnotify
from ..manifest import Manifest, ManifestError, load_manifest
from .controls import Input, KnobControls
from .core import Core
from .runner import ProcessRunner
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


def find_apps(folder: Path) -> list[Manifest]:
    """Every app in the folder. A broken one is logged and left out."""
    apps: dict[str, Manifest] = {}
    for place in sorted(folder.iterdir()) if folder.is_dir() else []:
        if not (place / "shuffy.toml").is_file():
            continue
        try:
            app = load_manifest(place)
        except ManifestError as exc:
            log.warning("app %s left out: %s", place.name, exc)
            continue
        if app.id in apps:
            log.warning("app %s left out: %s has the same id", place.name, apps[app.id].folder.name)
        else:
            apps[app.id] = app
    return list(apps.values())


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(prog="python -m shuffy.core", description="Shuffy OS on the real hardware.")
    parser.add_argument("--apps", type=Path, default=APPS, help="folder with the app folders (default: %(default)s)")
    parser.add_argument("--data", type=Path, default=Path(os.environ.get("STATE_DIRECTORY", "").split(":")[0] or DATA),
                        help="folder for what apps save (default: %(default)s)")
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
    with tempfile.TemporaryDirectory(prefix="shuffy-") as folder:
        core = Core(show=surface.show_frame, controls=knob, apps=find_apps(args.apps), poweroff=poweroff,
                    runner=ProcessRunner(args.data / "data", on_line=lambda line: log.info("app: %s", line)),
                    socket_path=Path(folder) / "app.sock",
                    boot=Settings(args.data / "device").start_app)
        try:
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
            core.close()


if __name__ == "__main__":
    main()
