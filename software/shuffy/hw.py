"""Hardware adapters. Real drivers are imported lazily, so the logic runs on a Mac.

  Pins            lgpio, direct. GPIO24 (LATCH) is NEVER opened here.
  Encoder         evdev reader for the rotary-encoder overlay (relative axis)
  OledPins        the two display pins for luma, through the same lgpio handle
  OledSurface     luma.oled on SPI (SH1106 or SSD1306, turned by config.OLED_ROTATE)
  NullSurface, NullEncoder   used when that part is missing
  systemd_poweroff()

Pins rules (why they look like this):
  - LATCH (GPIO24) is set high by firmware (gpio=24=op,dh) and driven low only by
    the systemd shutdown hook. Opening it here could glitch it low at start or
    turn it into an input at exit, and the board's pull-down would cut power.
  - luma's own default for the display's DC pin is GPIO24, which is our LATCH. So
    both display pins are always named here, and OledPins refuses any other pin.
  - Nothing is closed or released: the Pi kernel keeps the output level
    (persist_gpio_outputs), so closing the handle must not change the pins.
  - Only GPIO23 is an input, with no pull (the board has R2 and R3). That needs
    the SET_PULL_NONE flag: flags 0 would leave the Pi's default pull-down on.

Nothing here was run on a real board yet. See README.md, "First power-up".
"""

import logging
import queue
import subprocess
import threading

from . import config

log = logging.getLogger("shuffy")


class Pins:
    """GPIO through lgpio. `lg` can be a fake module in tests."""

    def __init__(self, lg=None):
        if lg is None:
            import lgpio as lg
        self._lg = lg
        self._h = lg.gpiochip_open(0)
        lg.gpio_claim_input(self._h, config.GPIO_BTN_SENSE, lg.SET_PULL_NONE)

    def button_pressed(self) -> bool:
        return bool(self._lg.gpio_read(self._h, config.GPIO_BTN_SENSE))

    def oled_pins(self) -> "OledPins":
        return OledPins(self._lg, self._h)


class OledPins:
    """The few RPi.GPIO calls that luma makes, done with lgpio, for the two display pins only."""

    OUT, LOW, HIGH = "out", 0, 1

    def __init__(self, lg, handle):
        self._lg = lg
        self._h = handle

    def _check(self, gpio: int):
        if gpio not in (config.GPIO_OLED_DC, config.GPIO_OLED_RES):
            raise ValueError(f"GPIO{gpio} is not a display pin")

    def setup(self, gpio: int, mode):
        self._check(gpio)
        self._lg.gpio_claim_output(self._h, gpio, 1)

    def output(self, gpio: int, level: int):
        self._check(gpio)
        self._lg.gpio_write(self._h, gpio, level)

    def cleanup(self, *args):
        pass  # nothing is released, see the rules above


class Encoder:
    """Reads REL_X events from the rotary-encoder overlay in a thread.

    The overlay makes the device appear as an input device. We pick the first
    device whose name contains "rotary", or the path in SHUFFY_ENCODER_DEV.
    """

    def __init__(self, path: str | None = None, on_turn=None):
        """`on_turn(steps)` is called from the thread. Without it, the steps wait for drain()."""
        import os
        import evdev
        from evdev import ecodes
        if path is None:
            path = os.environ.get("SHUFFY_ENCODER_DEV")
        if path is None:
            for candidate in (evdev.InputDevice(p) for p in evdev.list_devices()):
                if "rotary" in candidate.name.lower():
                    path = candidate.path
                    break
        if path is None:
            raise RuntimeError("rotary encoder input device not found (see README)")
        self._dev = evdev.InputDevice(path)
        self._q: queue.Queue = queue.Queue()
        self._put = on_turn or self._q.put
        self._rel_x = ecodes.REL_X
        self._ev_rel = ecodes.EV_REL
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        for ev in self._dev.read_loop():
            if ev.type == self._ev_rel and ev.code == self._rel_x:
                self._put(ev.value)

    def drain(self) -> int:
        total = 0
        while True:
            try:
                total += self._q.get_nowait()
            except queue.Empty:
                return total


class NullEncoder:
    def drain(self) -> int:
        return 0


class OledSurface:
    """Surface for ui.py on top of luma.oled. show() may raise; the app handles that."""

    def __init__(self, gpio, driver: str = config.OLED_DRIVER, rotate: int = config.OLED_ROTATE, spi=None):
        from luma.core.interface.serial import spi as luma_spi
        from luma.oled.device import sh1106, ssd1306
        from PIL import Image, ImageDraw, ImageFont
        serial = luma_spi(spi=spi, gpio=gpio, port=config.SPI_PORT, device=config.SPI_DEVICE,
                          gpio_DC=config.GPIO_OLED_DC, gpio_RST=config.GPIO_OLED_RES,
                          reset_hold_time=0.01, reset_release_time=0.1)
        cls = {"sh1106": sh1106, "ssd1306": ssd1306}[driver]
        self._device = cls(serial, rotate=rotate)
        self._image = Image.new("1", (self._device.width, self._device.height))
        self._draw = ImageDraw.Draw(self._image)
        self._font = ImageFont.load_default()

    def clear(self):
        self._draw.rectangle((0, 0, self._device.width - 1, self._device.height - 1), fill=0)

    def text(self, x: int, y: int, s: str):
        self._draw.text((x, y), s, fill=1, font=self._font)

    def rect(self, x0: int, y0: int, x1: int, y1: int):
        self._draw.rectangle((x0, y0, x1, y1), fill=1)

    def show(self):
        self._device.display(self._image)

    def show_frame(self, frame: bytes):
        """A finished picture from the core: 128x64, one bit per pixel, row by row, highest bit left."""
        from PIL import Image
        self._device.display(Image.frombytes("1", (128, 64), frame))

    def keep_picture(self):
        """Leave the last picture on when the program ends. luma would switch the display off."""
        self._device.persist = True


class NullSurface:
    """Used when the display is missing. Drawing does nothing; the logic still runs."""

    def clear(self):
        pass

    def text(self, x, y, s):
        pass

    def rect(self, x0, y0, x1, y1):
        pass

    def show(self):
        pass

    def show_frame(self, frame):
        pass

    def keep_picture(self):
        pass


def systemd_poweroff():
    # check=True: if this fails the app exits with an error and systemd restarts it,
    # so the knob keeps working.
    subprocess.run(["systemctl", "poweroff"], check=True)
