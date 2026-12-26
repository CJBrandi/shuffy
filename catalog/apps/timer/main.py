"""A kitchen timer. Turn to set the time, click to start and pause.

There is no sound yet, so the whole screen flashes when the time is up. The timer goes on
while you use other apps, but it can only flash when it is open.

This file draws and listens to the knob. The rules are in rules.py.
"""

import time

from rules import Timer, clock

from shuffy import App

app = App()
timer = Timer.load(app.data.load("timer", None), time.monotonic(), time.time())


def keep():
    """Saved after every click, so that nothing is lost when the power goes."""
    app.data.save("timer", timer.save(time.monotonic(), time.time()))


@app.on_move
def move(steps):
    timer.turn(steps)


@app.on_select
def click():
    timer.click(time.monotonic())
    keep()


@app.on_back
def back():
    stay = timer.back()
    keep()
    return stay


@app.on_close
def close():
    keep()


@app.on_tick(fps=4)
def tick(dt):
    before = timer.state
    timer.update(time.monotonic())
    if timer.state != before:
        keep()


def middle(screen, y, text, size=1, invert=False):
    screen.text((screen.WIDTH - screen.text_width(text, size)) // 2, y, text, size=size, invert=invert)


@app.on_draw
def draw(screen):
    now = time.monotonic()
    if timer.state == "done":
        lit = int(now * 2) % 2 == 0             # twice a second lit, twice a second dark
        if lit:
            screen.rect(0, 0, screen.WIDTH, screen.HEIGHT, fill=True)
        middle(screen, 16, "Time's up!", 2, invert=lit)
        middle(screen, 48, "click: again", invert=lit)
        return
    middle(screen, -1, {"set": "Timer", "running": "Timer", "paused": "Paused"}[timer.state])
    middle(screen, 10, clock(timer.left(now)), 3)
    if timer.state == "set":
        middle(screen, 49, "turn, then click")
        return
    screen.rect(4, 45, 120, 5)                  # how much is left
    screen.rect(4, 45, round(120 * timer.left(now) / timer.length), 5, fill=True)
    middle(screen, 52, "click: pause" if timer.state == "running" else "hold: cancel")


app.run()
