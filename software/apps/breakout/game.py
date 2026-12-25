"""The rules of Breakout. No drawing and no shuffy in here, so it can be tested by itself."""

import math
import random

WIDTH, HEIGHT = 128, 64
TOP = 10                        # the score is above this line
COLUMNS, ROWS = 8, 4
BRICK_W, BRICK_H = 16, 5        # with the gap to the next one
BRICKS_Y = 14
PADDLE_W, PADDLE_Y = 24, 60
BALL = 3
STEP = 4                        # pixels the paddle moves for one step of the control
LIVES = 3
QUIET_S = 12.0                  # after this long without the paddle the ball is turned downwards


class Game:
    def __init__(self):
        self._start()

    def _start(self):
        self.lives, self.score, self.level = LIVES, 0, 1
        self.paddle_x = (WIDTH - PADDLE_W) / 2
        self._new_level()

    def _new_level(self):
        self.bricks = {(c, r) for c in range(COLUMNS) for r in range(ROWS)}
        self._ready()

    def _ready(self):
        self.state = "ready"
        self.velocity = (0.0, 0.0)
        self._put_ball_on_paddle()

    def _put_ball_on_paddle(self):
        self.ball = (self.paddle_x + (PADDLE_W - BALL) / 2, float(PADDLE_Y - BALL))

    @property
    def speed(self) -> float:
        """Pixels a second"""
        return min(110.0, 48.0 + 8.0 * (self.level - 1))

    def move(self, steps: int):
        self.paddle_x = max(0.0, min(float(WIDTH - PADDLE_W), self.paddle_x + steps * STEP))
        if self.state == "ready":
            self._put_ball_on_paddle()

    def launch(self):
        """Send the ball off. After the last ball: a new game."""
        if self.state == "ready":
            self.state = "playing"
            self._quiet = 0.0
            self._aim(random.choice((-0.35, 0.35)))
        elif self.state == "over":
            self._start()

    def _aim(self, sideways: float):
        """Upwards. sideways from -1 to 1 is up to 60 degrees left or right."""
        angle = max(-1.0, min(1.0, sideways)) * math.radians(60)
        self.velocity = (self.speed * math.sin(angle), -self.speed * math.cos(angle))

    def update(self, dt: float):
        if self.state != "playing":
            return
        self._quiet += dt
        steps = max(1, math.ceil(self.speed * dt))      # at most one pixel at a time: nothing is jumped over
        for _ in range(steps):
            self._step(dt / steps)
            if self.state != "playing":
                return

    def _step(self, dt: float):
        (x, y), (vx, vy) = self.ball, self.velocity
        x += vx * dt
        if x < 0 or x > WIDTH - BALL:
            x, vx = max(0.0, min(float(WIDTH - BALL), x)), -vx
        elif self._hit(x, y):
            x, vx = x - vx * dt, -vx
        y += vy * dt
        if y < TOP:
            y, vy = float(TOP), abs(vy)
        elif self._hit(x, y):
            y, vy = y - vy * dt, -vy
        self.ball, self.velocity = (x, y), (vx, vy)

        if not self.bricks:
            self.level += 1
            self._new_level()
        elif vy > 0 and PADDLE_Y - BALL <= y < PADDLE_Y and self.paddle_x - BALL < x < self.paddle_x + PADDLE_W:
            middle = x + BALL / 2 - (self.paddle_x + PADDLE_W / 2)
            self.ball = (x, float(PADDLE_Y - BALL))
            self._aim(middle / (PADDLE_W / 2))
            self._quiet = 0.0
        elif y >= HEIGHT:
            self.lives -= 1
            if self.lives:
                self._ready()
            else:
                self.ball, self.state = (x, float(HEIGHT)), "over"
        elif self._quiet > QUIET_S and y > BRICKS_Y + ROWS * BRICK_H:
            # caught going to and fro: bring it back down
            self.velocity = (math.copysign(self.speed * 0.5, vx), self.speed * math.sqrt(0.75))

    def _hit(self, x: float, y: float) -> bool:
        """Take away one brick the ball touches."""
        for corner_x in (x, x + BALL - 1):
            for corner_y in (y, y + BALL - 1):
                brick = (int(corner_x // BRICK_W), int((corner_y - BRICKS_Y) // BRICK_H))
                if brick in self.bricks:
                    self.bricks.remove(brick)
                    self.score += 10
                    return True
        return False
