"""Physical controls -> named inputs. THE ONLY FILE THAT KNOWS WHAT THE CONTROLS ARE.

KnobControls below is a STAND-IN: the final controls are decided separately. Whatever
replaces it must provide these inputs, and nothing else in the platform has to change:
  move        +/- steps: next, previous, more, less
  select      choose
  home        leave the app        (the core keeps it, no app ever sees it)
  power_off   switch off           (the core keeps it, no app ever sees it)
Any other name is passed on to the app in front. The stand-in has no "home" yet.
"""

from dataclasses import dataclass
from typing import Protocol

from .. import buttons, config

SYSTEM = frozenset({"home", "power_off"})
POLL_S = 0.05


@dataclass(frozen=True)
class Input:
    name: str
    value: int = 1


class Controls(Protocol):
    def filenos(self) -> list[int]:
        """Files that become readable when there is something to poll."""

    def poll(self, now: float) -> list[Input]:
        """What happened since the last call."""

    def next_wakeup(self, now: float) -> float | None:
        """When to poll again even if no file is ready. None: sleep until one is."""


class KnobControls:
    """Turn = move, click = select, double click = alt, hold 2 s = power_off."""

    _NAMES = {"click": "select", "double": "alt", "long": "power_off"}

    def __init__(self, start_pressed: bool, now: float):
        self._gestures = buttons.GestureDecoder()
        self._steps = 0
        self._pressed = start_pressed
        self._was_pressed = start_pressed
        self._click_open_until = 0.0
        if start_pressed:
            self._gestures.swallow(now)      # the hold that switched shuffy on is no input

    def turned(self, steps: int):
        self._steps += steps

    def button(self, pressed: bool):
        self._pressed = pressed

    def filenos(self) -> list[int]:
        return []

    def poll(self, now: float) -> list[Input]:
        out = []
        if self._steps:
            out.append(Input("move", self._steps))
            self._steps = 0
        gesture = self._gestures.update(self._pressed, now)
        if self._was_pressed and not self._pressed:
            self._click_open_until = now + config.DOUBLE_CLICK_GAP_S + POLL_S
        self._was_pressed = self._pressed
        if gesture:
            out.append(Input(self._NAMES[gesture]))
        return out

    def next_wakeup(self, now: float) -> float | None:
        if self._pressed or now < self._click_open_until:
            return now + POLL_S
        return None
