"""The rules of Moonguard. No drawing and no shuffy in here, so they can be tested by themselves.

A place is an angle and a distance from the middle of the planet. The angle is in degrees,
0 is to the right and 90 is down. The distance is 1 at the edge of the screen.
"""

import random

STEP = 15               # degrees the moon goes for one step of the knob
ORBIT = 0.6             # where the moon is
PLANET = 0.18           # a rock that gets this far has hit
REACH = 22              # degrees to each side that the moon catches
LIVES = 3


def apart(a: float, b: float) -> float:
    """How far it is from angle b to angle a, the short way: -180 to 180."""
    return (a - b + 180) % 360 - 180


class Rock:
    def __init__(self, angle: float):
        self.angle = angle
        self.distance = 1.0
        self.past = False       # inside the orbit: the moon cannot stop it any more


class Game:
    def __init__(self, chance: random.Random | None = None):
        self.chance = chance or random.Random()
        self._start()

    def _start(self):
        self.moon = 0           # at the side, where no words are over it
        self.state = "ready"
        self.lives, self.score = LIVES, 0
        self.rocks: list[Rock] = []

    @property
    def speed(self) -> float:
        """How much distance a rock covers in a second."""
        return min(0.45, 0.22 + 0.004 * self.score)

    @property
    def gap(self) -> float:
        """Seconds from one rock to the next."""
        return max(0.65, 1.6 - 0.02 * self.score)

    def move(self, steps: int):
        if self.state in ("ready", "playing"):
            self.moon = (self.moon + steps * STEP) % 360

    def click(self):
        if self.state == "ready":
            self.state = "playing"
            self._send(self.moon)       # the first one shows what the moon is for
        elif self.state == "playing":
            self.state = "paused"
        elif self.state == "paused":
            self.state = "playing"
        else:
            self._start()

    def _send(self, angle: float):
        self._last = angle % 360
        self.rocks.append(Rock(self._last))
        self._wait = self.gap

    def update(self, dt: float):
        if self.state != "playing":
            return
        self._wait -= dt
        if self._wait <= 0:
            # not too far from the one before, so that there is time to get there
            turn = min(120, 45 + 3 * self.score)
            self._send(self._last + self.chance.uniform(-turn, turn))
        for rock in list(self.rocks):
            rock.distance -= self.speed * dt
            if not rock.past and rock.distance <= ORBIT:
                if abs(apart(rock.angle, self.moon)) <= REACH:
                    self.rocks.remove(rock)
                    self.score += 1
                    continue
                rock.past = True
            if rock.distance <= PLANET:
                self._hit()
                return

    def _hit(self):
        self.lives -= 1
        self.rocks = []
        self._wait = 1.5        # a moment to breathe
        if not self.lives:
            self.state = "over"
