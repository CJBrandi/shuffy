"""Moonguard: turn the knob to swing your moon round the planet, into the path of the rocks.

This file draws and listens to the knob. The rules are in rules.py.
"""

import math

from rules import ORBIT, Game

from shuffy import App

app = App()
game = Game()
best = app.data.load("best", 0)
MIDDLE_X, MIDDLE_Y = 64, 32
# the orbit is seen from the side, so it is twice as wide as high
WIDE, HIGH = 64, 32


def place(angle: float, distance: float) -> tuple[int, int]:
    """Where an angle and a distance are on the screen."""
    a = math.radians(angle)
    return round(MIDDLE_X + distance * WIDE * math.cos(a)), round(MIDDLE_Y + distance * HIGH * math.sin(a))


def keep_best():
    global best
    if game.score > best:
        best = game.score
        app.data.save("best", best)


@app.on_move
def move(steps):
    game.move(steps)


@app.on_select
def click():
    game.click()


@app.on_tick(fps=30)
def tick(dt):
    game.update(dt)
    if game.state == "over":
        keep_best()             # not during play: the card need not be written after every rock


@app.on_close
def close():
    keep_best()


def middle(screen, y, text):
    """Text in the middle of a line, on a dark strip so that it can be read over the drawing."""
    width = screen.text_width(text)
    x = (screen.WIDTH - width) // 2
    screen.rect(x - 2, y, width + 4, 10, fill=True, on=False)
    screen.text(x, y - 1, text)


@app.on_draw
def draw(screen):
    for angle in range(0, 360, 12):                     # the orbit, dotted
        screen.pixel(*place(angle, ORBIT))
    screen.circle(MIDDLE_X, MIDDLE_Y, 5)                # the planet
    screen.line(MIDDLE_X - 3, MIDDLE_Y - 2, MIDDLE_X + 1, MIDDLE_Y - 2)
    screen.line(MIDDLE_X - 1, MIDDLE_Y + 2, MIDDLE_X + 3, MIDDLE_Y + 2)
    x, y = place(game.moon, ORBIT)
    screen.circle(x, y, 4, fill=True)
    for rock in game.rocks:
        x, y = place(rock.angle, rock.distance)
        screen.rect(x - 1, y - 1, 3, 3, fill=True)
        screen.pixel(*place(rock.angle, rock.distance + 0.08))       # a short tail

    screen.text(0, -2, game.score)
    for i in range(game.lives):
        screen.rect(124 - i * 6, 1, 3, 3, fill=True)

    if game.state == "ready":
        middle(screen, 1, f"Best {best}" if best else "Moonguard")
        middle(screen, 54, "Click to start")
    elif game.state == "paused":
        middle(screen, 54, "Paused")
    elif game.state == "over":
        middle(screen, 13, "Game over")
        middle(screen, 41, f"Best {best}")
        middle(screen, 54, "Click: again")


app.run()
