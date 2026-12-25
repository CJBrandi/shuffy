import pytest

from shuffy import config, hw


class FakeLgpio:
    """Records every call. Stands in for the lgpio module."""

    SET_PULL_NONE = 128  # value from lg's PY_LGPIO/lgpio_extra.py

    def __init__(self, levels=None):
        self.calls = []
        self.levels = levels or {}

    def gpiochip_open(self, n):
        self.calls.append(("open", n))
        return 7

    def gpio_claim_output(self, h, gpio, level=0, flags=0):
        self.calls.append(("claim_output", gpio, level))

    def gpio_claim_input(self, h, gpio, flags=0):
        self.calls.append(("claim_input", gpio, flags))

    def gpio_write(self, h, gpio, level):
        self.calls.append(("write", gpio, level))

    def gpio_read(self, h, gpio):
        self.calls.append(("read", gpio))
        return self.levels.get(gpio, 0)

    def __getattr__(self, name):  # any other call (close, free, ...) is recorded
        def record(*args, **kwargs):
            self.calls.append((name,) + args)
        return record


def _gpio_args(calls):
    return [c[1] for c in calls if c[0] in ("claim_output", "claim_input", "write", "read")]


def test_latch_gpio24_is_never_touched():
    lg = FakeLgpio()
    pins = hw.Pins(lg)
    pins.button_pressed()
    oled = pins.oled_pins()
    oled.setup(config.GPIO_OLED_DC, oled.OUT)
    oled.output(config.GPIO_OLED_DC, oled.HIGH)
    with pytest.raises(ValueError):
        oled.setup(24, oled.OUT)       # luma's default DC pin is our LATCH
    with pytest.raises(ValueError):
        oled.output(24, oled.LOW)
    assert 24 not in _gpio_args(lg.calls)


class FakeSpi:
    def __init__(self):
        self.sent = 0

    def open(self, port, device):
        self.opened = (port, device)

    def writebytes(self, data):
        self.sent += len(data)

    def close(self):
        pass


@pytest.mark.parametrize("driver", ["sh1106", "ssd1306"])
def test_display_with_the_real_luma_library(driver):
    """Real driver code on a fake bus: right pins, right bus, a whole picture sent."""
    pytest.importorskip("luma.oled")
    lg, bus = FakeLgpio(), FakeSpi()
    surface = hw.OledSurface(hw.Pins(lg).oled_pins(), driver=driver, spi=bus)
    assert bus.opened == (0, 0)
    before = bus.sent
    surface.clear()
    surface.text(0, 0, "shuffy")
    surface.show()
    assert bus.sent - before >= 128 * 64 / 8
    outs = {c[1] for c in lg.calls if c[0] in ("claim_output", "write")}
    assert outs == {config.GPIO_OLED_DC, config.GPIO_OLED_RES} == {25, 22}


def test_a_finished_picture_goes_to_the_display_as_it_is():
    pytest.importorskip("luma.oled")
    surface = hw.OledSurface(hw.Pins(FakeLgpio()).oled_pins(), spi=FakeSpi())
    got = []
    surface._device.display = got.append
    surface.show_frame(bytes([0b10000001]) + bytes(1022) + bytes([1]))
    lit = [(x, y) for y in range(64) for x in range(128) if got[0].getpixel((x, y))]
    assert got[0].size == (128, 64) and lit == [(0, 0), (7, 0), (127, 63)]


def test_only_gpio23_is_claimed_as_input_and_with_no_pull():
    lg = FakeLgpio()
    hw.Pins(lg)
    inputs = [c for c in lg.calls if c[0] == "claim_input"]
    assert inputs == [("claim_input", 23, FakeLgpio.SET_PULL_NONE)]


def test_no_gpio_is_ever_released_or_closed():
    lg = FakeLgpio()
    pins = hw.Pins(lg)
    pins.oled_pins().cleanup()
    names = {c[0] for c in lg.calls}
    assert not names & {"close", "gpiochip_close", "gpio_free", "free"}


def test_button_reads_gpio23_high_means_pressed():
    lg = FakeLgpio(levels={23: 1})
    assert hw.Pins(lg).button_pressed() is True
    lg2 = FakeLgpio(levels={23: 0})
    assert hw.Pins(lg2).button_pressed() is False


def test_no_source_file_uses_gpiozero_or_opens_the_latch():
    import pathlib
    import re
    for path in pathlib.Path(hw.__file__).parent.glob("*.py"):
        text = path.read_text()
        assert not re.search(r"^\s*(import|from)\s+(gpiozero|RPi)", text, re.M), path.name
        if path.name != "config.py":
            assert "GPIO_LATCH" not in text, path.name
