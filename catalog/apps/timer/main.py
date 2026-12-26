"""A kitchen timer. Turn to set the time, click to start and pause.

When the time is up the whole screen flashes and it beeps for a minute. The timer goes on
while you use other apps, but it can only ring when it is open.

This file draws and listens to the knob. The rules are in rules.py.
"""

import time
from pathlib import Path

from rules import Timer, clock

from shuffy import App



def this_start() -> str | None:
    """A text that is different after each start of the computer. Only Linux has one."""
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return None


app = App()
BOOT = this_start()
timer = Timer.load(app.data.load("timer", None), time.monotonic(), time.time(), BOOT)


def keep():
    """Saved after every click, so that nothing is lost when the power goes."""
    app.data.save("timer", timer.save(time.monotonic(), time.time(), BOOT))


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
    if timer.ring(time.monotonic()):
        # if there is no sound, the flashing has to do: no message over it
        app.sound.tone(880, 0.15, failed=lambda error: None)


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
    middle(screen, 0, {"set": "Timer", "running": "Rings only if open", "paused": "Paused"}[timer.state])
    middle(screen, 10, clock(timer.left(now)), 3)
    if timer.state == "set":
        middle(screen, 49, "turn, then click")
        return
    screen.rect(4, 45, 120, 5)                  # how much is left
    screen.rect(4, 45, round(120 * timer.left(now) / timer.length), 5, fill=True)
    middle(screen, 52, "click: pause" if timer.state == "running" else "hold: cancel")


app.run()
