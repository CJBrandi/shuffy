# shuffy app platform: design

2026-12-25. Status: **approved by the owner, except the controls, which are being decided separately. Nothing built.**
Lines marked **(call)** were proposals of this document, accepted with it.
Hardware facts (pins, power) stay in `docs/DESIGN.md`. This work changes no hardware.

## Intent

shuffy uses a Raspberry Pi because of its computing power, and that power should go to apps. So:

1. A command-line-only Linux with as little as possible running in the background.
2. A platform on which anyone can write, share and install apps and games.
3. Easy APIs for the Pi's built-in Wi-Fi and for files. Bluetooth is for headphones and speakers only (owner, 2026-12-25).
4. Two ways to set it up: flash the SD card once, or run one command on a running Pi. Either way shuffy starts at every boot.

### Goals
- A first app takes a few lines of Python and runs in a simulator on the developer's own computer.
- An app can crash, freeze or use all the memory, and the owner can still go home and still power off.
- Installing an app is one choice on the device or one command.

### Not in this version
- Radios other than the Pi's own Wi-Fi and Bluetooth.
- Wi-Fi monitor mode and raw packet sending. Whether the stock driver allows it is not known.
- Several apps running at once. Music keeps playing after you leave the Music app; nothing else runs in the background.
- Accounts, payments, ratings, automatic updates.
- A desktop, a browser, or showing apps on HDMI.

### This would be a failure
- An app can cut the power or block the power button.
- The core itself becomes the background load it was meant to remove.
- Writing an app requires owning a shuffy.

## Constraints
- Pi Zero 2 W: four cores, 512 MB of memory, 2.4 GHz Wi-Fi, Bluetooth.
- Screen 128x64, one colour. No keyboard. Board rev 0.6 has one knob that turns and clicks; the final controls are decided separately.
- **GPIO24 holds the power on. No app and no part of the core may open it.** Firmware sets it high, the shutdown hook sets it low.
- A reboot cuts the power unless the knob is held.
- There is no battery reading. Power can vanish at any moment, so every write must survive that.
- The case covers HDMI and USB. A monitor and keyboard work only while the Pi is loose; later it is SSH.
- Nothing has run on real hardware yet, the existing player included.

## Approaches

| | How | For | Against |
|---|---|---|---|
| **1. Core service, each app its own program (chosen)** | A small service owns screen, controls and power; apps talk to it over a local socket | A bad app cannot take shuffy down; any language; real permissions | More work up front |
| 2. Python plugins inside one program | The core loads apps as modules | Quickest, least memory | One bad app stops everything; Python only; no permissions |
| 3. Apps drive the hardware | A launcher starts an app and gets out of the way | Least overhead | A frozen app blocks the power button; a wrong pin cuts the power. A frame is only 1 KB, so little speed is gained |

The project owner chose 1, and Wi-Fi and Bluetooth only (the Pi's own).

## Overview

```
  Music   Breakout   Nearby   your app       each: own process, own user, sandboxed
     \        |         |        /
      \   shuffy library (Python), or the socket protocol from any language
       \      |         |      /
   ------- /run/shuffy/app.sock -------
              shuffyd (core)                 launcher, controls, power, screen
     |          |            |          \
   screen    controls  NetworkManager   systemd (starts, limits and stops apps)
                                             BlueZ, ALSA, MPD: used directly by apps that have permission
```

## The core: `shuffyd`

Replaces `shuffy.app` as the program behind `shuffy.service`. Runs as root, opens no network port. Python, reusing `buttons.py`, `power.py`, `hw.py`, `mpd.py`, `bootconfig.py` and `sdnotify.py`.

**Sleeps unless something happens.** Today the player wakes 20 times a second. The core instead waits on the controls, sockets and timers together, and sleeps in between.

**Controls are a separate piece.** What the physical controls are, and which press does what, is **not decided here**. One file, `core/controls.py`, turns them into named inputs, and everything else only knows the names:

| Input | Meaning | Goes to |
|---|---|---|
| `move` (+/- steps) | Next, previous, more, less | App in front, menus |
| `select` | Choose | App in front, menus |
| any other name | Extra controls, if there are any | App in front |
| `home` | Leave the app | Core only |
| `power_off` | Switch off | Core only |

`home` and `power_off` never reach an app, so no app can block them. **Whatever controls are chosen must provide `move`, `select`, `home` and `power_off`.** Until then the file holds a stand-in that behaves like today's player: turn = `move`, click = `select`, double click = `alt`, hold 2 s = `power_off`. It has no `home` yet; the simulator has a Home button. The press that switches shuffy on still counts as nothing.

**App lifetime.** One app in front. Going home sends `close`; after 2 s the app is killed. A crash shows "*name* stopped" and returns home; the log is kept.

**After boot** shuffy opens the home list. A setting can open one app directly, so it can still act as a pure music player. **(call; today it starts playing at once)**

**If the core itself hangs or crashes**, systemd restarts it within about 20 s (as today). It stops any app left over from before and opens the home list.

**The `shuffy` command** talks to the core over a second local socket, open only to root and the owner's login (group `shuffy`). Apps cannot reach it.

**If a part is missing** (screen, controls), the core still runs and power-off still works, as today.

## Running an app

Each launch is a temporary systemd unit:
- its own throwaway user (`DynamicUser`), with one private data folder that survives (`StateDirectory`)
- system read-only, home folders hidden, no GPIO, no SPI, no raw input devices
- no network unless permitted
- at most 350 MB of memory, and the core is protected when memory runs out **(call)**
- all four cores available

The core recognises an app by the systemd unit its connection comes from, so an app cannot pretend to be another.

The sandbox guards against mistakes and nosy apps. It is not a promise against a determined attacker; the docs will say so.

### Permissions

| Name | Gives |
|---|---|
| *(none)* | Screen, controls, own data folder, a file the user picks |
| `sound` | Play sounds |
| `music` | Control the music player |
| `network` | Normal internet and local network connections |
| `wifi` | Scan, join, leave, hotspot, signal strength |
| `files` | Read the shared folder |
| `files-write` | Read and change the shared folder |

Shown before installing. An update that asks for more must be confirmed again.

## Protocol (version 1)

A Unix socket. Each message is a 4-byte length, a 1-byte type and the content: `J` for JSON, `F` for a frame.
- App to core: `hello` (protocol version), frames, `quit`, and requests with an id (Wi-Fi, file picker, text entry).
- Core to app: `welcome` (screen size, granted permissions), `input` (name, value), `key`, `close`, `frame_done`, replies.
- A frame is 1024 bytes: 128x64, one bit per pixel, row by row. The app sends the next one after `frame_done`, so a fast app cannot flood the screen.
- A malformed message ends that app, never the core.

It will be documented in full so that C, Rust or Go apps can use it without the library.

## Python library

```python
from shuffy import App

app = App()
score = 0

@app.on_move
def move(steps):
    global score
    score += steps

@app.on_tick(fps=30)
def tick(dt): ...

@app.on_draw
def draw(screen):
    screen.text(0, 0, f"Score {score}")

app.run()
```

Also `@app.on_select`, `@app.on("name")` for any other input, and `@app.on_close`.

| Part | Offers |
|---|---|
| `screen` | text, line, rect, circle, image, sprite, pixel; the Pillow image itself for anything else |
| `app.ui` | `menu`, `confirm`, `message`, `ask_text` (letters chosen with `move` and `select`) |
| `app.data` | private folder; `load` and `save` for settings, safe against power loss |
| `app.pick_file(".txt")` | the core shows a file list and hands over just that one opened file, with no permission needed |
| `files` | list, open and save in the shared folder |
| `sound` | play a file, a tone, or samples made by the app |
| `music` | play, pause, next, what is playing |
| `wifi` | `scan()`, `join()`, `hotspot()`, `status()` |
| `app.background(fn, done)` | slow work off the drawing thread |

- Wi-Fi goes through the core to NetworkManager. For the internet, apps use ordinary Python.
- Wi-Fi and Bluetooth share one radio, so heavy use of one slows the other. Joining a network or opening a hotspot drops the current connection, SSH included; the API docs must say so.
- **Bluetooth is for sound only:** headphones, speakers and other sound devices, connected in Settings. No gamepads or keyboards, and no Bluetooth for apps. (Owner, 2026-12-25.)
- The spare pins on J3 are left for a later version. **(call)**

### Sound
MPD now sets the volume by itself, so sound from other apps would bypass the limit that protects your ears. The volume moves into ALSA, for everything together: one adjustable volume, then a fixed 9 dB cut, then the mixer. 100 % stays as loud as today, 30 % stays the starting volume. `move` changes it in Music; everywhere else it is in Settings. The limit covers every normal app, but an app with the `sound` permission that deliberately goes around ALSA's default output could exceed it.

**As built (2026-12-26):** apps never touch the sound card. The core plays their sounds, one at a time, so going around the limit is not possible. The mixer adds what comes in, so the limit is shared: music gets three quarters of it, an app one quarter, and both together never exceed 9 dB below full. Music is therefore 2.5 dB quieter than before.

## Apps as packages

An app is a folder:

```
breakout/
  shuffy.toml
  main.py
  assets/
```

```toml
id = "io.github.someone.breakout"
name = "Breakout"
version = "1.0.0"
api = 1
run = "main.py"            # or a compiled program for 64-bit ARM
permissions = ["sound"]
requires = []              # Python packages, ready-built ones only
```

**Install from**
- **Catalog:** the Apps screen on the device, or `shuffy install breakout`. The catalog is one JSON file in this repository; people add an app by pull request. Each entry has a version, a link and a checksum, which is verified.
- **A link:** `shuffy install github.com/someone/breakout`. Marked as not checked by anyone.
- **A file or folder:** `shuffy install ./breakout`.

**Steps:** download to a temporary folder, check size, paths and manifest, show permissions, fetch required packages, then swap into place in one move. Power loss at any point leaves the old version or the new one. Nothing from the package runs during installation. App data survives updates; removing an app asks about its data.

Updates are checked only when asked for, never in the background.

### The `shuffy` command

| On the device | On a developer's computer |
|---|---|
| `install`, `remove`, `list`, `update` | `new`: start an app from a template |
| `run`, `logs` | `sim`: run it in the simulator |
| `status`, `uninstall` | `pack`: make one file |
| | `push`: copy to a shuffy over SSH and start it |

### Simulator
`shuffy sim ./breakout` runs the real core with pretend hardware and opens a local web page: the screen, and controls worked by mouse or keyboard. Wi-Fi and Bluetooth return sample results. Permissions are checked but not enforced by a sandbox. Mac and Linux; Windows through WSL. **(call)**

## Apps that come with it

| App | Why |
|---|---|
| Music | Today's player, moved onto the platform |
| Apps | Catalog, install, remove |
| Settings | Wi-Fi, Bluetooth, volume, start app, about |
| Breakout | Sample game: `move` is the paddle |
| Nearby | Sample radio app: Wi-Fi networks around you |
| Drop | Sample file app: shows an address and a code; a phone on the same network uploads files |

The last three are samples to learn from. **(call)**

Shared files live in `/srv/shuffy`, with music in `/srv/shuffy/music`. An existing `/srv/music` is kept and linked, not moved.

## Linux

Base: **Raspberry Pi OS Lite, 64-bit, Trixie.** It has no desktop already. The one-line installer also accepts Bookworm.

- **Off:** timed package and manual-page jobs, modem support, serial login, Bluetooth until something uses it, cloud-init after the first boot.
- **On demand:** MPD starts with music and stops when music is stopped.
- **Kept:** Wi-Fi, SSH if enabled, the `shuffy.local` name, and the login screen for a loose Pi on a monitor.
- With timed package jobs off there are no automatic security updates; `shuffy update --system` runs them on request.

**Targets, to be measured on a real Pi:** core below 1 % of one processor core when idle, below 60 MB of memory; at least 30 frames a second; home screen within 25 s of power-on. These are targets, not results.

## Installing

One installer does all the work, and both routes use it, so they cannot drift apart.

### One command
On a Pi with a monitor, or over SSH:

```
curl -fsSL https://raw.githubusercontent.com/CJBrandi/shuffy/main/install.sh | sudo sh
```

It checks the Pi and system version, downloads the released version, verifies its checksum, and runs today's `software/install.sh`, extended. Safe to run again; that is also how the core is updated. It keeps backups of changed system files, and `shuffy uninstall` puts them back. It asks for a restart and never restarts by itself.

### Flashing the card
The image is the official Raspberry Pi OS Lite image with the same installer run inside it, built on GitHub for each release.
- With Raspberry Pi Imager, a small list file makes shuffy selectable, so Imager can fill in the user, Wi-Fi and SSH.
- With any other flasher it still works: shuffy starts, and Wi-Fi is set on the device.
- There is no default password, and SSH stays off until the user turns it on.
- `config.txt` already contains the line that holds the power, so a flashed card also works in a finished shuffy.

**Risk:** the first start may restart by itself to enlarge the file system, and a restart cuts the power on the finished board. This must be tested. If it does, the instructions will say to switch it on again.

## Files in the repository

```
install.sh                 the one-line installer
software/shuffy/           library, core, command, simulator
software/apps/             the six apps
software/install.sh        does the installing
image/                     builds the SD image
catalog/index.json         the app list
docs/apps/                 how to write an app, API, protocol, permissions
```

## Testing

| Where | What |
|---|---|
| Any computer | Core, protocol, packages, permissions, library, all apps in the simulator. Hostile cases: app freezes, crashes, floods, sends rubbish, broken or malicious package, power loss in the middle of an install |
| ARM Linux in a virtual machine (not Docker) | Installer twice in a row, uninstall, image contents, the sandbox really refusing files, network and GPIO |
| Real Pi, by the owner | A written checklist: screen, controls, power, sound, radios, boot time, idle load |

Existing tests for power, latch, `config.txt` and buttons must keep passing. **Nothing will be called working on hardware until the last row is done.**

## Order of work
Each step ends in something usable.
1. Core, protocol, library, simulator, Breakout. *An app you can play on your computer.*
2. Packages, `shuffy` command, catalog, Apps screen.
3. Sound, Music, files, Wi-Fi, Bluetooth, Settings, Nearby, Drop.
4. One-line installer, trimmed Linux, SD image.
5. Developer guide; README, build guide and website brought up to date.

Publishing (pushing, making a release) happens only when the owner says so. The one-line command and the catalog work only after that.

## Left to the builder
Module layout, fonts and drawing details, exact timeouts, message field names, catalog fields, look of the simulator page.

Confirm at the start, because the design leans on them:
- ALSA: volume stage plus fixed cut in front of `dmix`, and MPD using it
- the list format Raspberry Pi Imager expects for a custom image with cloud-init
