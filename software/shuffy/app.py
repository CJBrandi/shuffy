"""Main loop: wires the pure logic (power, buttons, ui) to the hardware.

Failure rules:
  - A failed display write or drawing is logged once and the frame is skipped.
  - A missing display or encoder does not stop the power logic.
  - An MPD failure is logged; MPD is connected again on the next click.

Volume: MPD does it. It is always set before the first song starts.

Shutdown rules (finally block, runs on power-off, SIGTERM and crash):
  - MPD is told to stop, so that the music does not run into the power cut.
  - LATCH (GPIO24): not touched here at all. The systemd shutdown hook drives it
    low, after systemd has stopped this service.
  - On a planned power-off, systemctl poweroff is called last.

The battery is not measured (no part on the board can), so there is no
percentage and no warning: an empty battery simply switches the player off.
"""

import logging
import time

from . import buttons, config, sdnotify, ui
from .power import Mode, PowerController

log = logging.getLogger("shuffy")

RENDER_S = 0.25      # display refresh period
TITLE_S = 2.0        # how often the title is fetched from MPD
WATCHDOG_S = 1.0     # systemd watchdog ping period


class App:
    def __init__(self, *, pins, encoder, surface, mpd_factory, poweroff,
                 clock=time.monotonic, sleep=time.sleep, notify=sdnotify.notify):
        self.pins = pins
        self.encoder = encoder
        self.surface = surface
        self.mpd_factory = mpd_factory
        self.poweroff = poweroff
        self.clock = clock
        self.sleep = sleep
        self.notify = notify

        self.decoder = buttons.GestureDecoder()
        self.controller: PowerController | None = None
        self.volume = config.VOLUME_START
        self.mpd = None
        self.title = ""
        self.playing = False
        self._shuffled = False
        self.off_reason: str | None = None
        self._display_failing = False
        self._next_render = 0.0
        self._next_title = 0.0
        self._next_watchdog = 0.0

    # -- lifecycle -------------------------------------------------------------
    def boot(self):
        # GPIO24 (LATCH) is left alone: firmware holds it high.
        now = self.clock()
        pressed = self.pins.button_pressed()
        if pressed:
            self.decoder.swallow(now)  # releasing the start hold is not a click
        self.controller = PowerController(start_pressed=pressed)
        log.info("boot: mode=%s", self.controller.mode.value)
        for action in self.controller.start_actions():
            self.execute(action)

    def run(self):
        self.boot()
        while self.off_reason is None:
            self.tick()
            self.sleep(config.TICK_S)
        self.sleep(1.5)  # keep the power-off message on screen a moment

    def shutdown(self):
        """Always called on exit. See the module docstring."""
        if self.mpd is not None:
            self._safe("stopping the music", self.mpd.stop)
        self._drop_mpd()
        if self.off_reason is not None:
            log.info("powering off: %s", self.off_reason)
            self.poweroff()

    # -- one tick --------------------------------------------------------------
    def tick(self):
        now = self.clock()
        if now >= self._next_watchdog:
            self.notify("WATCHDOG=1")
            self._next_watchdog = now + WATCHDOG_S

        pressed = self.pins.button_pressed()
        gesture = self.decoder.update(pressed, now)

        deltas = self._drain_encoder()
        if deltas and self.controller.mode is Mode.PLAYER:
            self.volume = max(0, min(100, self.volume + deltas * config.VOLUME_STEP))
            if self.mpd is not None:       # otherwise it is set when MPD is connected again
                self._set_volume()

        actions = self.controller.step(pressed, gesture)
        for action in actions:
            self.execute(action)

        if now >= self._next_render:
            self._next_render = now + RENDER_S
            self.render()

    def _drain_encoder(self) -> int:
        try:
            return self.encoder.drain()
        except Exception:
            log.exception("encoder read failed")
            return 0

    # -- actions ---------------------------------------------------------------
    def execute(self, action):
        kind = action[0]
        if kind == "start_audio":
            self._start_audio()
        elif kind == "toggle_play":
            self._mpd_call("toggle_play")
        elif kind == "next":
            self._mpd_call("next")
        elif kind == "power_off":
            self.off_reason = action[1]
            self._draw(ui.render_message, title="Powering off", detail=action[1])
        else:
            raise ValueError(action)

    def _start_audio(self):
        self._shuffled = False
        self._drop_mpd()
        self._mpd_call("shuffle")

    def _set_volume(self):
        try:
            self.mpd.set_volume(self.volume)
        except Exception:
            log.exception("volume failed")
            self._drop_mpd()

    def _mpd_call(self, name: str):
        """Run an MPD command. Connects (again) if needed.

        Until the library has been shuffled once, any command does that instead,
        so a click also recovers from an MPD that was not ready at start.
        """
        try:
            if self.mpd is None:
                self.mpd = self.mpd_factory()
                self.mpd.set_volume(self.volume)
            if not self._shuffled:
                self.mpd.shuffle_all()
                self._shuffled = True
            elif name != "shuffle":
                getattr(self.mpd, name)()
        except Exception:
            log.exception("MPD %s failed", name)
            self._drop_mpd()
        self._next_title = 0.0  # show the new state at once

    def _drop_mpd(self):
        if self.mpd is not None:
            try:
                self.mpd.close()
            except Exception:
                pass
            self.mpd = None
        self.playing = False

    def _safe(self, what: str, fn, *args):
        try:
            fn(*args)
        except Exception:
            log.exception("%s failed", what)

    # -- screen ----------------------------------------------------------------
    def render(self):
        if self.controller.mode is Mode.OFF:
            return  # keep the power-off message
        now = self.clock()
        if self.mpd is not None and now >= self._next_title:
            self._next_title = now + TITLE_S
            self._refresh_title()
        self._draw(ui.render_player, title=self.title, volume=self.volume, playing=self.playing)

    def _draw(self, screen, **values):
        try:
            screen(self.surface, **values)
        except Exception:
            log.exception("drawing failed")
            return
        self._show()

    def _show(self):
        try:
            self.surface.show()
            if self._display_failing:
                log.info("display works again")
            self._display_failing = False
        except Exception as exc:
            if not self._display_failing:
                log.warning("display write failed (frames skipped until it recovers): %s", exc)
            self._display_failing = True

    def _refresh_title(self):
        try:
            self.title = self.mpd.current_title()
            self.playing = self.mpd.state() == "play"
        except Exception:
            log.exception("MPD status failed")
            self._drop_mpd()


def main():  # pragma: no cover - needs the Pi
    import logging as _logging
    import signal
    import sys

    from . import hw
    from .mpd import MPDClient

    _logging.basicConfig(level=_logging.INFO, stream=sys.stderr,
                         format="%(asctime)s %(levelname)s %(message)s")
    # systemd stops us with SIGTERM: turn it into an exception so finally runs
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))

    pins = hw.Pins()
    try:
        surface = hw.OledSurface(pins.oled_pins())
    except Exception:
        log.exception("display not found: running without a screen")
        surface = hw.NullSurface()
    try:
        encoder = hw.Encoder()
    except Exception:
        log.exception("encoder not found: running without the dial")
        encoder = hw.NullEncoder()

    app = App(
        pins=pins,
        encoder=encoder,
        surface=surface,
        mpd_factory=MPDClient,
        poweroff=hw.systemd_poweroff,
    )
    sdnotify.notify("READY=1")
    try:
        app.run()
    finally:
        app.shutdown()


if __name__ == "__main__":  # pragma: no cover
    main()
