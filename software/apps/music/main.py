import textwrap
import time

from library import Library

from shuffy import App

app = App()
music: dict = {}                    # what the player does, see docs/apps/protocol.md
volume = None                       # or {"percent", "output"}; music plays without it too
stuck = None                        # when turning did not change the volume
heard = 0.0                         # when `music` arrived: the song goes on without news
back = None                         # what leads from the playing screen to where the user came from


def show_player(leave):
    global back
    back = leave


library = Library(app, lambda: music.get("loaded", False), show_player)


def music_changed(state):
    global music, heard, back
    first, lost = not music, bool(back) and music["loaded"] and not state["loaded"]
    music, heard = state, time.monotonic()
    if first or lost:       # lost: the player was started again, for example
        back = None
        app.ui.clear()
        library.home()


def volume_changed(state):
    global volume, stuck
    volume, stuck = state, None


def volume_stuck(error):
    global stuck
    stuck = time.monotonic()


def music_failed(error):
    global music, back
    music, back = {}, None      # if it works again, everything starts over
    app.ui.clear()
    app.ui.message(error, app.quit)


app.watch("music", music_changed, music_failed)
app.watch("volume", volume_changed, lambda error: volume_changed(None))


@app.on_select
def select():
    if back:
        app.music.toggle()


@app.on_double
def double():
    if back:
        app.music.next()


@app.on_triple
def triple():
    if back:
        app.music.previous()


@app.on_move
def move(steps):
    if back:
        app.volume.change(steps, volume_stuck)


@app.on_back
def leave():
    global back
    to, back = back, None       # the lists are open now, no longer the playing screen
    if to:
        to()
    return bool(to)


@app.on_tick(fps=1)
def tick(dt):
    pass            # draws again, for the time


def clock(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02}"


def clip(text):
    return text if len(text) <= 21 else text[:20] + "~"


@app.on_draw
def draw(screen):
    if not back or not music["loaded"]:     # until the player has answered
        screen.text(0, 0, "Music")
        screen.line(0, 11, screen.WIDTH - 1, 11)
        screen.text(0, 24, "One moment...")
        return
    if music["playing"]:
        screen.sprite(0, 2, ["#...", "###.", "####", "####", "###.", "#..."])
        screen.text(8, 0, "playing")
    else:
        screen.text(0, 0, "stopped" if music["ended"] else "paused")
    if stuck and time.monotonic() < stuck + 2:     # not a message, which would cover the song
        screen.text(screen.WIDTH - screen.text_width("can't change"), 0, "can't change")
    elif volume:
        level = "BT " * (volume["output"] == "bluetooth") + f"{volume['percent']}%"
        screen.text(screen.WIDTH - screen.text_width(level), 0, level)

    lines = textwrap.wrap(music["title"].strip() or "Unknown song", 21)
    screen.text(0, 13, lines[0])
    if len(lines) > 1:
        screen.text(0, 24, lines[1] if len(lines) == 2 else clip(lines[1] + " " * 21))
    screen.text(0, 37, clip(music["artist"].strip() or "Unknown artist"))

    length = music["duration"]
    played = music["elapsed"] + (time.monotonic() - heard if music["playing"] else 0)
    if length:
        played = min(played, length)
    now = clock(played)
    screen.text(0, 52, now)
    if length:
        end = clock(length)
        x0, x1 = screen.text_width(now) + 4, screen.WIDTH - screen.text_width(end) - 4
        screen.text(x1 + 4, 52, end)
        screen.rect(x0, 55, x1 - x0, 5)
        screen.rect(x0, 55, (x1 - x0) * played / length, 5, fill=True)


app.run()
