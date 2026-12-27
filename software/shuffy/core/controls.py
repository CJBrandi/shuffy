"""Physical controls -> named inputs. THE ONLY FILE THAT KNOWS WHAT THE CONTROLS ARE.

shuffy has one knob that turns and clicks:
  move        turned: +/- steps
  select      clicked
  double      clicked twice    (only while `multi` is on, because it makes every click wait)
  triple      clicked 3 times  (the same)
  back        held 0.6 s: one level back
  home        held 3 s: to the menu        (the core keeps it, no app ever sees it)
  power_off   held 10 s: switch off        (the core keeps it, no app ever sees it)
Holds act while the knob is still down, each once.
"""

from dataclasses import dataclass
from typing import Protocol

SYSTEM = frozenset({"home", "power_off"})
BACK_S, HOME_S, OFF_S = 0.6, 3.0, 10.0
GAP_S = 0.3         # longest pause between the clicks of a double or triple click
POLL_S = 0.05       # how often to look while the knob is held

_HOLDS = ((BACK_S, "back"), (HOME_S, "home"), (OFF_S, "power_off"))
_CLICKS = {1: "select", 2: "double", 3: "triple"}


@dataclass(frozen=True)
class Input:
    name: str
    value: int = 1


class Controls(Protocol):
    multi: bool     # does the app in front want double and triple clicks? Turning it off drops a click still waiting

    def filenos(self) -> list[int]:
        """Files that become readable when there is something to poll."""

    def poll(self, now: float) -> list[Input]:
        """What happened since the last call."""

    def next_wakeup(self, now: float) -> float | None:
        """When to poll again even if no file is ready. None: sleep until one is."""

    def held(self, now: float) -> float:
        """Seconds the button has been held so far. 0.0 if it is up."""


class KnobControls:
    def __init__(self, start_pressed: bool, now: float):
        self._multi = False
        self._waiting: list[tuple] = []     # what the hardware reported and poll() has not seen yet
        self._level = start_pressed         # the button after everything in _waiting
        self._down_at: float | None = None  # stays None for the press that switched shuffy on: it is no input
        self._holds = 0                     # how many of _HOLDS have acted in this press
        self._clicks = 0
        self._up_at = 0.0

    @property
    def multi(self) -> bool:
        return self._multi

    @multi.setter
    def multi(self, on: bool):
        self._multi = on
        if not on:
            self._clicks = 0   # discard before a queued turn can flush the old app's click

    # -- called by whatever reads the hardware ---------------------------------------
    def turned(self, steps: int):
        if not self._level and steps:       # a wobble while pressing must not change the choice
            self._waiting.append(("turn", steps))

    def button(self, pressed: bool, at: float | None = None):
        """`at`: when it happened, if the hardware knows. Otherwise the time of the next poll."""
        if pressed != self._level:
            self._level = pressed
            self._waiting.append(("down" if pressed else "up", at))

    # -- called by the core ------------------------------------------------------------
    def filenos(self) -> list[int]:
        return []

    def poll(self, now: float) -> list[Input]:
        out: list[Input] = []
        steps = 0
        waiting, self._waiting = self._waiting, []
        for kind, value in waiting:
            if kind == "turn":
                self._report_clicks(out)        # a turn ends the clicking, and must not overtake it
                steps += value
                continue
            if steps:
                out.append(Input("move", steps))
                steps = 0
            at = now if value is None else value
            self._time_passes(at, out)
            if kind == "down":
                self._down_at, self._holds = at, 0
            else:
                self._released(at, out)
        if steps:
            out.append(Input("move", steps))
        self._time_passes(now, out)
        return out

    def next_wakeup(self, now: float) -> float | None:
        if self._waiting:
            return now
        if self._down_at is not None:
            return now + POLL_S
        return self._up_at + GAP_S if self._clicks else None

    def held(self, now: float) -> float:
        return 0.0 if self._down_at is None else now - self._down_at

    # -- inside --------------------------------------------------------------------------
    def _time_passes(self, now: float, out: list[Input]):
        if self._down_at is not None:
            for seconds, name in _HOLDS[self._holds:]:
                if now < self._down_at + seconds:
                    break
                self._report_clicks(out)
                self._holds += 1
                out.append(Input(name))
        if self._down_at is None and now >= self._up_at + GAP_S:
            self._report_clicks(out)

    def _released(self, at: float, out: list[Input]):
        if self._down_at is not None and not self._holds:
            self._clicks += 1
            self._up_at = at
            if not self.multi or self._clicks == max(_CLICKS):
                self._report_clicks(out)
        self._down_at = None

    def _report_clicks(self, out: list[Input]):
        if self._clicks:
            out.append(Input(_CLICKS[self._clicks]))
            self._clicks = 0
