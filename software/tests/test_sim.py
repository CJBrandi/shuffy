"""End-to-end simulation: the real App and Pins on a model board.

The model follows the power circuit of docs/DESIGN.md: the 5 V is on while the knob
is held or GPIO24 is high. The program must never touch GPIO24; only the firmware
(at start) and the shutdown hook (at the end) do.
"""

from shuffy import config, hw
from shuffy.app import App
from shuffy.power import Mode
from test_app import FakeMpd, FakeSurface


class Board:
    """Clock, lgpio and power switch in one."""

    SET_PULL_NONE = 128

    def __init__(self):
        self.t = 0.0
        self.press_until = 0.0
        self.levels = {}
        self.gpios_touched = set()

    @property
    def powered(self):
        return self.t < self.press_until or self.levels.get(config.GPIO_LATCH) == 1

    def sleep(self, seconds):
        self.t += seconds

    def gpiochip_open(self, chip):
        return 1

    def gpio_claim_output(self, handle, gpio, level=0, flags=0):
        self.gpio_write(handle, gpio, level)

    def gpio_claim_input(self, handle, gpio, flags=0):
        self.gpios_touched.add(gpio)

    def gpio_write(self, handle, gpio, level):
        self.gpios_touched.add(gpio)
        self.levels[gpio] = level

    def gpio_read(self, handle, gpio):
        assert gpio == config.GPIO_BTN_SENSE
        return int(self.t < self.press_until)


def test_a_whole_day():
    board = Board()
    board.press_until = 5.0
    assert board.powered
    board.levels[config.GPIO_LATCH] = 1        # firmware, gpio=24=op,dh in config.txt
    board.t = 4.0                              # the app starts while the knob is still held
    log, off = [], []
    surface = FakeSurface()
    pins = hw.Pins(board)
    app = App(pins=pins, encoder=hw.NullEncoder(), surface=surface, mpd_factory=lambda: FakeMpd(log),
              poweroff=lambda: off.append(True), clock=lambda: board.t, sleep=board.sleep,
              notify=lambda s: None)
    app.boot()

    def run(seconds):
        end = board.t + seconds
        while board.t < end and app.off_reason is None:
            app.tick()
            board.sleep(config.TICK_S)
            assert board.powered

    run(60.0)
    assert app.controller.mode is Mode.PLAYER and log == [("vol", config.VOLUME_START), "shuffle"]
    assert "playing" in surface.texts
    board.press_until = board.t + 0.2          # click
    run(5.0)
    assert log[1:] == ["shuffle", "toggle"]
    board.press_until = board.t + 3.0          # hold: off
    run(3.0)
    assert app.off_reason == "button"
    app.shutdown()
    assert off == [True] and log[-2:] == ["stop", "close"]
    assert board.gpios_touched == {config.GPIO_BTN_SENSE}
    board.levels[config.GPIO_LATCH] = 0        # shutdown hook
    board.press_until = board.t
    assert not board.powered
