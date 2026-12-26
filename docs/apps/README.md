# Make an app for shuffy

An app is a folder with a small Python program. You write and try it on your own computer (Mac or Linux), without a shuffy.

**Early days:** this runs on a computer only, nothing has run on a real shuffy yet. Music, volume, Wi-Fi and sounds of apps are built and tested with the real Linux programs on pretend radios and a pretend sound card. Bluetooth is for headphones and speakers only, apps cannot use it. `shuffy install` works on a computer; on the device it comes with the installer for the device.

## Start

You need Python 3.11 or newer. From the folder of this repository:

```
python3 -m venv .venv
```

```
.venv/bin/pip install -e software
```

Make an app and try it:

```
.venv/bin/shuffy new my-game
```

```
.venv/bin/shuffy sim my-game
```

A page opens with shuffy's screen and knob. Change `my-game/main.py`, save, and the app starts again by itself (after changes to Python files, `shuffy.toml`, pictures and programs; for anything else stop with Ctrl+C and start again). Several folders after `sim` give you the menu, as on the device, and `shuffy sim` alone opens shuffy's own and the installed apps. A bigger example is [Breakout](../../software/apps/breakout).

## The smallest app

```python
from shuffy import App

app = App()
score = 0

@app.on_move
def move(steps):
    global score
    score += steps

@app.on_draw
def draw(screen):
    screen.text(0, 0, f"Score {score}")

app.run()
```

## App

| | |
|---|---|
| `@app.on_move` | `fn(steps)`: +1 is next, -1 is previous. Quick turns arrive added up |
| `@app.on_select` | `fn()`: click |
| `@app.on_back` | `fn()`: the knob was held for a moment. Return `True` to stay, for example after leaving a sub-page. Otherwise, and without this function, the app ends |
| `@app.on_double`, `@app.on_triple` | `fn()`: double and triple click. An app that uses either gets every click 0.3 seconds later, because shuffy waits for the next one; not while a ready-made screen is open. If you use only one of them, the other counts as 2 or 3 clicks |
| `@app.on("name")` | `fn(value)`: any other input, by its name |
| `@app.on_tick(fps=30)` | `fn(dt)`: called again and again, for games. `dt` is the time since the last call in seconds, at most 0.25 |
| `@app.on_draw` | `fn(screen)`: draw everything. The screen is empty each time. Called when something may have changed |
| `@app.on_close` | `fn()`: the app ends. Save now, you have 2 seconds |
| `app.quit()` | End the app |
| `app.redraw()` | Draw again. Rarely needed: inputs, ticks and results do it for you |
| `app.background(fn, done)` | Slow work: `fn()` runs beside the app, then `done(result)` is called |
| `app.permissions` | What the app may use |
| `app.run()` | Start. Always the last line |

Your functions run one after the other, so they never disturb each other. If one takes long, the app stands still: put slow work in `app.background`. An app without `on_tick` uses no processor time while nothing happens.

Holding the knob for 3 seconds always leads to the menu and 10 seconds switch shuffy off. Your app never sees those. An app that does not end within 2 seconds is stopped.

```python
import time
from shuffy import App

app = App()
answer = "Thinking..."

def slow():
    time.sleep(1)
    return "Done!"

def done(result):
    global answer
    answer = result

@app.on_draw
def draw(screen):
    screen.text(0, 0, answer)

app.background(slow, done)
app.run()
```

## Screen

128 wide, 64 high. `(0, 0)` is the top left corner. A pixel is on or off. Drawing outside the screen is harmless.

| | |
|---|---|
| `screen.text(x, y, text, size=1, invert=False)` | Letters are 6 wide and 11 high, times `size`. 21 fit on a line. Latin letters only, others become `?` |
| `screen.text_width(text, size=1)` | Its width, for centring |
| `screen.rect(x, y, w, h, fill=False, on=True)` | `on=False` erases |
| `screen.circle(x, y, r, fill=False)` | |
| `screen.line(x0, y0, x1, y1)` | |
| `screen.pixel(x, y, on=True)` | |
| `screen.sprite(x, y, rows)` | A small picture as text, `#` is on |
| `screen.paste(x, y, image)` | A [Pillow](https://pillow.readthedocs.io) picture |
| `screen.image` | The whole screen as a Pillow picture, for anything else |
| `screen.WIDTH`, `screen.HEIGHT` | 128, 64 |

```python
from shuffy import App

app = App()
x = 60

@app.on_tick(fps=30)
def tick(dt):
    global x
    x = (x + 40 * dt) % 128

@app.on_draw
def draw(screen):
    screen.sprite(x, 28, [
        ".#.#.",
        "#####",
        "#####",
        ".###.",
        "..#..",
    ])
    title = "Hello"
    screen.text((screen.WIDTH - screen.text_width(title, size=2)) // 2, 0, title, size=2)

app.run()
```

## Ready-made screens

| | |
|---|---|
| `app.ui.menu(title, items, chosen, at=0, left=None)` | `chosen(number)`, the first item is 0. `at` is the row to start on, `left()` is called on back. `update(items)` on the result changes the rows while it is open |
| `app.ui.long_menu(title, total, fetch, chosen, at=0, left=None, first_rows=())` | For hundreds of rows. `fetch(first, done)` must call `done(texts)`, now or later, with the 50 texts from number `first` on, or `done([])` if that failed. `first_rows` stand before them and count too |
| `app.ui.row(left, right)` | One line for a menu, with `right` at the right edge |
| `app.ui.busy(text, left=None)` | For something that takes a while. Call `close()` on what it returns. `left()` is called if the user does not want to wait |
| `app.ui.confirm(question, answered)` | `answered(True)` for yes. Starts on No |
| `app.ui.message(text, done=None)` | Wraps long lines and scrolls |
| `app.ui.clear()` | Takes all open screens away, for example when a service has stopped working |
| `app.ui.ask_text(title, entered, start="", limit=63)` | Typing with the knob. `entered(text)`, or `entered(None)` if the user left |

While one is open, your own functions get no `move`, `select` or `back`. Back closes it; for a question that means no, for a menu that nothing is chosen. While typing, back goes from the characters to the groups, then deletes, and leaves when the text is empty.

```python
from shuffy import App

app = App()
speeds = ["Slow", "Normal", "Fast"]
speed = 1

def chosen(number):
    global speed
    speed = number
    app.ui.message(f"Speed is now {speeds[number]}.")

@app.on_select
def select():
    app.ui.menu("Speed", speeds, chosen)

@app.on_draw
def draw(screen):
    screen.text(0, 0, f"Speed: {speeds[speed]}")
    screen.text(0, 53, "Click to change")

app.run()
```

```python
from shuffy import App

app = App()
name = "you"

def entered(text):
    global name
    if text:
        name = text

@app.on_select
def select():
    app.ui.ask_text("Your name", entered, limit=12)

@app.on_draw
def draw(screen):
    screen.text(0, 0, f"Hello {name}")

app.run()
```

## Music, volume and Wi-Fi

shuffy does the work and the answer comes later, so your app never stands still. `done(result)` gets the answer. `failed(text)` is called if it did not work; without it the text is shown on the screen. The app needs the permission `music` or `wifi` in its `shuffy.toml`.

| | |
|---|---|
| `app.music.toggle()`, `.next()`, `.previous()` | Pause or play, next song, previous song |
| `app.music.play(what, id=None, at=0, shuffle=False)` | `what` is `"songs"`, `"artist"` or `"playlist"`, the last two with an `id` from `list` |
| `app.music.list(what, id, first, done)` | `what` may also be `"artists"` and `"playlists"`. `done` gets the `total` and 50 `items` from `first` on |
| `app.music.letters(what, done)` | First letters of all songs or artists, with how many there are and where they start |
| `app.volume.change(steps, failed=None)` | Louder or quieter, 2 % a step. `failed(error)` if it did not work; without it nothing shows |
| `app.wifi.scan(done)`, `app.wifi.join(id, password, done)` | Networks around you, and connecting to one |
| `app.watch("music", changed)` | `changed(state)` now and after every change. Also `"volume"` and `"wifi"`. A third function, `failed(error)`, is called if it does not work or stops working. Without it, an error is only shown if the first answer is one |

`app.request(do, args, done, failed)` sends any request from [protocol.md](protocol.md#requests), and `app.ask(text, do, args, done, left)` also shows `text` until the answer comes. If the user does not want to wait, `left()` is called and `done` never is.

The fields of the answers are in [protocol.md](protocol.md#requests).

**In the simulator all of this is pretend.** You hear nothing. There are 120 songs and three playlists. The networks are `Home` (password `shuffy123`), `Cafe` (open), `School` (a kind shuffy cannot join) and `Far Away` (never answers). Searching and connecting take a moment, as they would on the device.

## Sounds

With the permission `sound`. Nothing here waits, the sound starts a moment later. `failed(text)` is called if it did not work; without it the text is shown on the screen.

| | |
|---|---|
| `app.sound.tone(440, 0.2)` | A tone: its height in Hz and how long in seconds |
| `app.sound.play("jump.wav")` | A WAV file from your app's folder, or an open file. Other kinds, like MP3, are refused |
| `app.sound.samples(data, rate=44100, channels=1)` | Numbers you made yourself: signed 16-bit, low byte first, 8000 to 48000 a second |
| `app.sound.stop()` | Silence your sounds |

Sounds are never louder than the volume the user set, which has a fixed limit. One sound at a time: a new one ends the one before, and starts a quarter of a second later then. On the headphone jack it mixes with the music, 12 dB below the limit, so that both together stay under it. Bluetooth headphones take one program at a time: while music plays there, your sounds are not heard. Your sounds stop when your app ends.

## Shared files

The shared folder is where the user's own files are (`/srv/shuffy` on a shuffy; its folder `music/` is the music). The permission `files` reads it, `files-write` also changes it. Paths are relative to the folder, `""` is the folder itself. Anything that leads outside, like `..` or a link, is refused.

| | |
|---|---|
| `app.files.list("notes")` | What is in a folder: entries with `name`, `size` and `is_folder`. Names that begin with a dot are left out |
| `app.files.open("notes/a.txt")` | An ordinary Python file, `"rb"` by default; `"r"` for text |
| `app.files.open("a.txt", "w")` | Write a file (`"wb"` for bytes). The folder must be there. The new file appears under its name only when you close it without an error; leaving a `with` block through an exception throws it away, so does a file you forget to close |
| `app.files.free()` | Free space in bytes |

What fails raises `FilesError` (`from shuffy import FilesError`) with a short sentence you can show: `app.ui.message(str(error))`. Songs you save under `music/` show up in Music by themselves.

**One file without a permission:** `app.pick_file(".txt", done)` shows the files of the shared folder that end like that. `done(file)` gets the one the user chose, open for reading as bytes, or `None` if they went back.

```python
from shuffy import App

app = App()
first_line = "Click to choose"

def chosen(file):
    global first_line
    if file:
        with file:
            first_line = file.readline().decode("utf-8", "replace")[:21]

@app.on_select
def select():
    app.pick_file(".txt", chosen)

@app.on_draw
def draw(screen):
    screen.text(0, 0, first_line)

app.run()
```

**In the simulator** you hear nothing, and the shared folder is `~/.cache/shuffy-sim/files`.

## Your tile in the menu

Without a picture the menu shows the first letter of the name. For a picture, put a PNG of exactly 24x24 pixels in the app's folder and add this to `shuffy.toml`. Light pixels are lit, dark and see-through ones are not:

```toml
icon = "icon.png"
```

## Saving

`app.data.save(name, value)` keeps numbers, text, lists and dictionaries. `app.data.load(name, default)` gets them back, or the default if there is nothing yet. If the power goes while saving, the old value is still there. `app.data.folder` is your own folder, for any other file.

```python
from shuffy import App

app = App()
visits = app.data.load("visits", 0) + 1
app.data.save("visits", visits)

@app.on_draw
def draw(screen):
    screen.text(0, 0, f"Visit number {visits}")

app.run()
```

In the simulator this is stored in `~/.cache/shuffy-sim/`.

## shuffy.toml

```toml
id = "io.github.yourname.my-game"   # yours alone: small letters, digits, dots and -
name = "My game"                    # at most 20 letters
version = "1.0.0"
api = 1
run = "main.py"                     # or a program for 64-bit ARM Linux
permissions = []                    # what it needs, see below
requires = []                       # Python packages, like ["requests>=2.31"]
```

Permissions are `sound`, `music`, `network`, `wifi`, `files` and `files-write`. **On a shuffy permissions are enforced**: Linux locks each app in while it runs. **The simulator does not enforce them**, there an app can do whatever you can. So try it with `shuffy push` too.

What every app has on a shuffy:
- its own folder, `app.data.folder`, which no other app can read. Everything else on the card is read-only or hidden, and `/tmp` is empty at each start
- 350 MB of memory. If it needs more, Linux ends it, and shuffy says so and goes back to the menu
- no internet without `network`, no shared folder without `files`, no sound card at all (shuffy plays your sounds), no Bluetooth, no pins and no root rights at all

## Installing apps

```
.venv/bin/shuffy install my-game
```

| | |
|---|---|
| `shuffy install <what>` | A folder, a file, a link, `github.com/someone/app`, or a name from the app list. Shows what the app wants to do and asks |
| `shuffy list` | What is installed, and where it came from |
| `shuffy update [app]` | Newer versions, from where each app came from. On the shuffy, `shuffy update --shuffy` gets the newest Shuffy OS and `shuffy update --system` updates Raspberry Pi OS |
| `shuffy remove <app>` | Asks whether to delete what it saved as well. What stays is not given to an app from somewhere else without asking |
| `shuffy run <app>` | Opens an app on the shuffy or simulator that is running |
| `shuffy logs [app]` | What the last app printed, also why it stopped |
| `shuffy status` | Whether shuffy is running, and which app is open |
| `shuffy push <folder> <shuffy>` | Puts your app on a real shuffy over SSH and opens it, like `shuffy push my-game pi@shuffy.local`. Again after each change: that is the quickest way to try it |
| `shuffy uninstall` | On the shuffy only: removes Shuffy OS and puts the system's settings back |
| `shuffy pack <folder>` | Makes one file of your app, to give it to others: [publishing.md](publishing.md) |

The **Apps** tile in the menu does the same with the knob: get apps from the app list, update and remove them. Links cannot be typed there. An app from a link that is installed already can be updated there too.

You can install, update and remove apps while shuffy or `shuffy sim` is running: the menu changes at once, and an app that is open saves and closes first. `shuffy sim my-game` shows only the apps you named, so installed ones do not appear there. With two simulators open, the commands reach the first one.

`--yes` answers the questions with yes. On a computer the installed apps are in `~/.cache/shuffy-sim/installed`. Installed apps are not kept apart from your computer: install only what you trust.

## Other languages

Any program that can open a Unix socket can be an app: [protocol.md](protocol.md).
