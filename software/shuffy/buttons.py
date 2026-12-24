"""Encoder push-button gestures: click, double click, long press. Pure logic.

Rules:
  - "long": held for LONG_PRESS_S. Fires once while still held, and no click follows.
  - "click": released before LONG_PRESS_S, and no second press within DOUBLE_CLICK_GAP_S.
  - "double": two short presses whose releases are within DOUBLE_CLICK_GAP_S.
A single click is only reported after the double-click gap has passed, so a
double click never also reports a click.
"""

from . import config


class GestureDecoder:
    def __init__(self, long_s: float = config.LONG_PRESS_S,
                 gap_s: float = config.DOUBLE_CLICK_GAP_S):
        self._long_s = long_s
        self._gap_s = gap_s
        self._down_at: float | None = None
        self._long_fired = False
        self._pending_click_at: float | None = None

    def swallow(self, now: float):
        """The button is already down and that press must produce no gesture at all."""
        self._down_at = now
        self._long_fired = True

    def update(self, pressed: bool, now: float) -> str | None:
        """Feed the button level and time. Returns a gesture name or None.

        Call on every tick. Gestures come out of the call that observes them.
        """
        if self._down_at is None:
            if pressed:
                if self._pending_click_at is not None and now - self._pending_click_at > self._gap_s:
                    # the earlier click is final; the new press starts on the next tick
                    self._pending_click_at = None
                    return "click"
                self._down_at = now
                self._long_fired = False
                return None
            if self._pending_click_at is not None and now - self._pending_click_at > self._gap_s:
                self._pending_click_at = None
                return "click"
            return None

        if pressed:
            if not self._long_fired and now - self._down_at >= self._long_s:
                self._long_fired = True
                self._pending_click_at = None
                return "long"
            return None

        # released
        was_long = self._long_fired
        self._down_at = None
        self._long_fired = False
        if was_long:
            return None
        if self._pending_click_at is not None and now - self._pending_click_at <= self._gap_s:
            self._pending_click_at = None
            return "double"
        self._pending_click_at = now
        return None
