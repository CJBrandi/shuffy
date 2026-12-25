# shuffy emulator

A shuffy on your computer, for developing Shuffy OS. It runs the **real firmware** on pretend hardware: pins, display chip, knob, power circuit and music service. It has its own window and needs no Docker or virtual machine.

It is a development tool. The small demo on the website is something else: neither uses the other. To try a single app while writing it, `shuffy sim` is quicker.

## Start
**As an app (nothing else to install).** Build it once, with [uv](https://docs.astral.sh/uv/):

```
uv run --no-project --python 3.13 emulator/build_app.py
```

The app is then in `emulator/dist/`, for the kind of computer you built it on: `shuffy emulator.app` on a Mac, a folder with `shuffy emulator.exe` on Windows. It is not signed by a known developer, so a downloaded copy has to be allowed once in the system's settings.

**From the repository:** `emulator/emu` (Windows: `emulator\emu`). Needs Python 3.11 or newer. The first start fetches about 30 MB into `~/.shuffy-emulator`.

## Window
- **Scroll with the mouse over the dial** to turn it. **Click** to click, keep the button down to hold. Space presses it too.
- Off? Hold the dial for a second, as on the real one.
- **Load firmware…**, or drop a folder or zip on the window. Click a version in the list to go back to it. **Load again** takes the same folder once more after you changed something.
- **Pull battery out** cuts the power at once.

## For AI agents
Run commands. No server to set up, and answers are a few words. `emu help` has everything.

```
emu load software                                   # install this folder and start it
emu do turn 2, click, wait "Wi-Fi", see             # several steps, then the screen as text
emu do hold 0.7, wait, shot                         # a small picture, only when the text is not enough
emu log 20
emu shuffy install my-game --yes                    # the shuffy command, as if typed on the device over SSH
```

- `emu` is `emulator/emu`, or `shuffy emulator.app/Contents/MacOS/emu`, or `emu.cmd` in the Windows folder.
- Put steps into one `do`. It stops at the first one that fails, says why, and ends with 1.
- `wait "text"` instead of `sleep`. `[x]` in the text is what is highlighted.
- It works with or without the window; with it, a person can watch.
- Two at once: give each its own `SHUFFY_EMU_HOME`. Without use for 30 minutes it ends itself.

## Firmware
A folder like `software/`, a zip with one inside, or `git:<branch, tag or commit>` of this repository. If it has Shuffy OS (`shuffy/core/__main__.py`), that is started, also while `shuffy.service` still names the old player; `emu boot player` and the button in the window change that. Otherwise the program is the one its `shuffy.service` names. Each version is kept; what is on the card is shared by all of them, like on one SD card. The card is the folder `~/.shuffy-emulator/card`, with places as on Linux: `/var/lib/shuffy`, `/srv/music`, `/etc/shuffy-device`. Firmware that opens those with `Path` or `open` gets the ones on the card.

## Like the real one
- The display gets the real bytes and is mounted upside down, as on board rev 0.6: the wrong driver or rotation shows.
- GPIO24 holds the power. Letting go too early, `config.txt` without it, or a program that touches it: the power goes.
- The knob's switch chatters for 3 ms at every press and release. Firmware that does not filter it counts extra clicks.
- Today's player looks at the button once per loop. On a very busy computer it can miss a short click, as it would on a busy Pi.
- Text is read from the pixel font that Shuffy OS draws with. Today's player uses another font, so `see` and `wait "text"` cannot read its screen: use `shot` and `status`.
- `shuffy.service` rules: started again after a crash, watchdog, 15 s to stop. Then the real `shuffy-latch` hook runs.
- Pulling the battery ends every process at once.

## Not like the real one
- Linux itself, its start-up time, the installer, and the walls around apps.
- Wi-Fi, Bluetooth and sound: music plays silently, with made-up songs.
- Speed: your computer is far faster than a Pi Zero 2 W.
- On Windows the shutdown hook only runs if Git is installed; otherwise its effect is assumed.

**Passing here does not mean it works on hardware.**

## Tests
`python -m pytest emulator/tests` with `pytest` and `requirements.txt` installed. `tests/test_layer.py` tries what Windows gets on any system; `.github/workflows/emulator.yml` runs everything on real Windows and Mac and builds both apps.
