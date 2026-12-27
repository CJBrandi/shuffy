# shuffy emulator

A shuffy on your computer, for developing Shuffy OS. It runs the **real firmware** on pretend hardware: pins, display chip, knob and power circuit, and on a pretend Linux: music, volume, Wi-Fi and Bluetooth. It has its own window and needs no Docker or virtual machine.

It is a development tool. The small demo on the website is something else: neither uses the other. To try a single app while writing it, `shuffy sim` is quicker.

## Start
**As an app (nothing else to install).** Download it from the [newest release](https://github.com/CJBrandi/shuffy/releases/latest) and unpack it:

| | | |
|---|---|---|
| Windows | `shuffy-emulator-windows.zip` | Open `shuffy emulator.exe` in the folder. "Windows protected your PC" appears once: **More info**, **Run anyway** |
| Mac | `shuffy-emulator-mac-apple.zip`, for older ones with an Intel chip `shuffy-emulator-mac-intel.zip` | Open it. macOS refuses the first time: **System Settings**, **Privacy & Security**, **Open Anyway** |
| Linux | `shuffy-emulator-linux-x64.tar.gz`, or `-arm64` | Run `./shuffy-emulator` in the folder |

The questions come because the apps are not signed by a paid developer account.

To build the app for your kind of computer yourself, with [uv](https://docs.astral.sh/uv/), into `emulator/dist/`:

```
uv run --no-project --python 3.13 emulator/build_app.py
```

**From the repository:** `emulator/emu` (Windows: `emulator\emu`). Needs Python 3.11 or newer. The first start fetches about 30 MB of Python packages into `~/.shuffy-emulator`, and a start after `emulator/requirements.txt` has changed fetches what is new. `emu help` fetches nothing.

## Window
- **Scroll with the mouse over the dial** to turn it. **Click** to click, keep the button down to hold. Space presses it too.
- Off? Hold the dial for a second, as on the real one.
- **Load firmware…**, or drop a folder or zip on the window. Click a version in the list to go back to it. **Load again** takes the same folder once more after you changed something.
- **Pull battery out** cuts the power at once.

## For AI agents
Run commands. No server to set up, and answers are a few words. `emu help` has everything.

```
emu speed full                                      # quicker for trying out; emu speed pi before you call it done
emu load software                                   # install this folder and start it
emu do turn 2, click, wait "Wi-Fi", see             # several steps, then the screen as text
emu do hold 0.7, wait, shot                         # a small picture, only when the text is not enough
emu log 20
emu shuffy install my-game --yes                    # the shuffy command, as if typed on the device over SSH
```

- `emu` is `emulator/emu`, or `shuffy emulator.app/Contents/MacOS/emu`, or `emu.cmd` in the Windows folder, or `emu` in the Linux one.
- Put steps into one `do`. It stops at the first one that fails, says why, and ends with 1.
- `wait "text"` instead of `sleep`. `[x]` in the text is what is highlighted.
- It works with or without the window; with it, a person can watch.
- Two at once: give each its own `SHUFFY_EMU_HOME`. Without use for 30 minutes it ends itself.

## Firmware
A folder like `software/`, a zip with one inside, or `git:<branch, tag or commit>` of this repository. If it has Shuffy OS (`shuffy/core/__main__.py`), that is started, whether `shuffy.service` names it or the old player; as long as both are there, `emu boot player` and the button in the window change that. Otherwise the program is the one its `shuffy.service` names. Each version is kept; what is on the card is shared by all of them, like on one SD card. The card is the folder `~/.shuffy-emulator/card`, with places as on Linux: `/var/lib/shuffy`, `/srv/music`, `/srv/shuffy`, `/etc/shuffy-device`. Firmware that opens those with `Path` or `open` gets the ones on the card.

## Like the real one
- The display gets the real bytes and is mounted upside down, as on board rev 0.6: the wrong driver or rotation shows.
- GPIO24 holds the power. Letting go too early, `config.txt` without it, or a program that touches it: the power goes.
- The knob's switch chatters for 3 ms at every press and release. Firmware that does not filter it counts extra clicks.
- Today's player looks at the button once per loop. On a very busy computer it can miss a short click, as it would on a busy Pi.
- Text is read from the pixel font that Shuffy OS draws with. Today's player uses another font, so `see` and `wait "text"` cannot read its screen: use `shot` and `status`.
- `shuffy.service` rules: started again after a crash, watchdog, 15 s to stop. Then the real `shuffy-latch` hook runs.
- Pulling the battery ends every process at once.

- Shuffy OS talks to the same parts of Linux as on the device, in their own language, and does not know that they are pretend:

| Part | What there is |
|---|---|
| Music | MPD's protocol on port 6600, with the outputs of the firmware's own `etc/mpd-os.conf` or `etc/mpd.conf.shuffy`. Songs and playlists are real files in `srv/music` on the card: put your own there |
| Volume | `aplay`, `amixer` and the volume controls from the firmware's `etc/asound-os.conf`. A control starts at its loudest, as in ALSA. `emu status` says how loud the sound would be |
| Wi-Fi | NetworkManager on a D-Bus system bus: search, join, wrong password, saved networks, on and off |
| Bluetooth | BlueZ and BlueALSA on the same bus: search, pair, connect, headphones that come back by themselves |
| Name | hostnamed |
| Folders | `/var/lib/shuffy`, `/run/shuffy`, `/srv/music`, `/srv/shuffy`, `/etc/shuffy-device` and a few more, for programs that use `Path` or `open` |

## Speed and memory of the Pi
Programs of the shuffy run as slowly as on a Pi Zero 2 W and get as little memory. `emu speed full`, or the button in the window, switches that off; `emu speed pi` switches it on. Both start the firmware again, and the choice is kept.

- **Speed:** each program waits for as long as the Pi would have needed for the same work. That is waiting, so it costs this computer nothing. A computer slower than a Pi stays slower.
- **Memory:** all programs of the shuffy together get 290 MB. When they use more, the biggest is ended, as Linux does, and `emu log` says so. `emu status` shows how much is in use.

**Both numbers are estimates.** Nobody has measured Shuffy on a Pi. The speed (`PI` in `guest/layer/pi_pace.py`) lies between what two published tests give, and those are a factor of six apart: the real one may be about 1.5 times as fast or as slow, or more. To correct it, run `python3 pi_pace.py` on the real thing and put the number there. The memory (`MEMORY_MB` in `device.py`) is 512 MB less a guess for Linux and what runs beside Shuffy.

Not slowed down: Linux starting, the SD card, the wire to the display, MPD, Wi-Fi and Bluetooth. Four programs that are busy at once do not get in each other's way more than on this computer. The Pi's swap, which is slow but lets programs grow further, is missing. Programs that are not Python are neither slowed nor counted. Linux gives processor time instead of instructions, so Pi speed is rougher there. A Mac in a virtual machine may not count instructions: then the speed follows from processor time, and programs can be several times slower than on a Pi (4.6 times was seen on GitHub's), so that quick clicks get lost. Such a Mac therefore starts at full speed, unless you choose `emu speed pi`; the log and the button say that it is inexact.

## Break things
`emu world` shows the networks with their passwords, the headphones, how loud it is, and what can be broken. `emu break <what>` and `emu mend <what>` work at any time and also as steps in `emu do`:

```
emu do break "Pocket Buds", wait, see       # they go out of range or run empty
emu break Home                              # the network is gone; also: internet, networkmanager
emu break mpd                               # also: dac, mixer, bluez, pairing, a2dp, busy, card (full)
```

What is broken stays broken until it is mended, also after switching off.

## Not like the real one
Nothing here was ever compared with a real shuffy: none has been built. The parts of Linux follow their documentation, and what the tests in `software/tests/real` saw on a real Debian 13 with pretend radios. The list of what is known to differ:

- **Sound:** nothing is heard. The loudness is calculated, not measured.
- **Radios:** the networks and headphones are made up, and searching and connecting take one to three seconds instead of up to thirty. There is one Bluetooth radio, which BlueZ switches on when it starts. The internet is this computer's. `emu shuffy` also works without Wi-Fi, while SSH would not.
- **Linux:** starts in half a second instead of about 20. Only what is listed above exists. Other programs of the Pi, such as `nmcli`, end with an error and a line in the log. Other calls on the bus end with the error of an unknown method.
- **D-Bus:** no program is turned away for lack of rights, and services do not start by being called.
- **Rights:** the firmware runs as you, not as root, and no walls are around apps.
- **Folders:** a path given as plain text to something else than `open`, or to another program, is a path of this computer.
- **A full card** refuses new files and folders of the firmware. Files that are already open can still grow, and so can those that pip writes.
- **After pulling the battery out,** everything written is still there. A real card can lose the last seconds.
- **Python packages of apps** are fetched for this computer, not for the Pi: one may exist for the one and not for the other.
- **The Python** is this computer's, 3.11 or newer; the Pi has 3.11 or 3.13.
- **`install.sh` and the SD card image** are not tried here.
- **On Windows** the shutdown hook only runs if Git is installed; otherwise its effect is assumed. Links, file locks and Unix sockets are replaced by what Windows has. Sounds of apps and the file picker say that Windows cannot do that.

**Passing here does not mean it works on hardware.**

## Tests
`python -m pytest emulator/tests` with `pytest` and `requirements.txt` installed. `tests/test_layer.py` tries what Windows gets on any system; `.github/workflows/emulator.yml` runs everything on real Windows and Mac and builds both apps.
