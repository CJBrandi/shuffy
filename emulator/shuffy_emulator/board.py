"""The power circuit and the pins of board rev 0.6 (docs/DESIGN.md).

The power is on while the battery is there and the knob is pressed OR GPIO24 (LATCH) is high.
Without anyone driving it, the board pulls GPIO24 low.
"""

from collections.abc import Callable

BUTTON, LATCH, OLED_RESET, OLED_DC = 23, 24, 22, 25


class Board:
    def __init__(self, on_power: Callable[[bool], None], say: Callable[[str], None]):
        self._on_power = on_power
        self._say = say
        self.battery = True
        self.knob = False
        self.powered = False
        self.pins: dict[int, tuple[str, int]] = {}      # pin -> ("in" or "out", level), as last set up

    @property
    def latch(self) -> bool:
        return self.pins.get(LATCH) == ("out", 1)

    def set_battery(self, there: bool):
        self.battery = there
        self._update()

    def set_knob(self, pressed: bool):
        self.knob = pressed
        self._update()

    def set_pin(self, pin: int, mode: str, level: int, by: str):
        if not self.powered:
            return
        self.pins[pin] = (mode, level)
        if pin == LATCH and by == "firmware":
            self._say("WARNING: the firmware touched GPIO24, which holds the power on. No program may do that")
        self._update()

    def _update(self):
        powered = self.battery and (self.knob or (self.powered and self.latch))
        if powered != self.powered:
            self.powered = powered
            self.pins = {}
            self._on_power(powered)
