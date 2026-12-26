"""The rules of the timer. No drawing and no shuffy in here, so they can be tested by themselves.

Times are in seconds. `now` is a clock that only goes forward (time.monotonic), `wall` is the
time of day (time.time). The first one starts again when the computer does, which `boot` tells:
it is another text after each start, or None where that cannot be known. The time of day may be
set at any moment, for example once the Wi-Fi is there, so it only counts after a new start.
"""

import math

SHORT = 10 * 60         # up to here the knob sets half minutes, above it whole ones
LONGEST = 180 * 60
FORGOTTEN = 3600        # an alarm that rang unseen for longer than this is not shown
RINGS = 60              # once a second, then only the screen goes on flashing


def clock(seconds: float) -> str:
    """Rounded up, so that 0:00 appears only when the time is really over."""
    minutes, seconds = divmod(math.ceil(seconds), 60)
    return f"{minutes}:{seconds:02}"


class Timer:
    def __init__(self):
        self.state = "set"          # "set", "running", "paused" or "done"
        self.length = 5 * 60
        self._left = 0.0            # while paused
        self._end = 0.0             # while running, on the clock that only goes forward
        self._rings = 0             # how often it has rung
        self._next = 0.0            # when it rings again

    def turn(self, steps: int):
        if self.state != "set":
            return
        for _ in range(min(abs(steps), 500)):
            if steps > 0:
                self.length = min(LONGEST, self.length + (30 if self.length < SHORT else 60))
            else:
                self.length = max(30, self.length - (30 if self.length <= SHORT else 60))

    def click(self, now: float):
        if self.state == "set":
            self.state, self._end = "running", now + self.length
        elif self.state == "running":
            self.state, self._left = "paused", self.left(now)
        elif self.state == "paused":
            self.state, self._end = "running", now + self._left
        else:
            self.state = "set"

    def back(self) -> bool:
        """The knob was held. True: the app stays. A running timer is never stopped by this."""
        if self.state in ("paused", "done"):
            self.state = "set"
            return True
        return False

    def left(self, now: float) -> float:
        if self.state == "running":
            return max(0.0, self._end - now)
        return {"set": self.length, "paused": self._left, "done": 0}[self.state]

    def update(self, now: float):
        if self.state == "running" and now >= self._end:
            self.state = "done"

    def ring(self, now: float) -> bool:
        """Asked again and again. True: make a sound now."""
        if self.state != "done":
            self._rings = 0
            return False
        if self._rings == RINGS or (self._rings and now < self._next):
            return False
        self._next = (self._next if self._rings else now) + 1
        self._rings += 1
        return True

    def save(self, now: float, wall: float, boot: str | None = None) -> dict:
        saved = {"length": self.length, "state": self.state}
        if self.state == "running":
            saved["end"] = wall + self.left(now)
            if boot:
                saved["mono"], saved["boot"] = now + self.left(now), boot
        elif self.state == "paused":
            saved["left"] = self._left
        return saved

    @classmethod
    def load(cls, saved, now: float, wall: float, boot: str | None = None) -> "Timer":
        """What save() returned, maybe long ago. Anything else gives a new timer."""
        timer = cls()
        try:
            length, state = saved["length"], saved.get("state")
            if not 30 <= length <= LONGEST:
                return timer
            timer.length = int(length)
            if state == "paused":
                timer._left = float(min(saved["left"], timer.length))
                timer.state = "paused"
            elif state == "running":
                if boot and saved.get("boot") == boot:
                    left = saved["mono"] - now
                else:
                    left = saved["end"] - wall
                left = min(left, timer.length)      # a clock set back: never longer than was chosen
                if left > 0:
                    timer.state, timer._end = "running", now + left
                elif left > -FORGOTTEN:
                    timer.state = "done"
        except (KeyError, TypeError, ValueError, AttributeError):
            pass
        return timer
