# shuffy emulator: design

2026-12-25. Status: **approved by the owner** ("yes build it"), with two changes they added: it must run lightly on Mac and Windows, and be cheap for AI agents to use, so commands instead of MCP.

## Intent
A shuffy on your computer that behaves like the real one, so people and AI agents can test software before hardware exists. It ships in the repository.

**Failure would be:** it accepts software that would fail on the real board; it slows the computer down; an agent spends more on reading the emulator than on its work.

## Approaches
| | For | Against |
|---|---|---|
| **Run the real firmware on pretend parts (chosen)** | Tests the hardware code too; light | Linux itself is not emulated |
| Extend `shuffy sim` | Exists already | Skips pins, display chip, power circuit |
| Emulate a whole Pi (QEMU) | Real Linux | Slow and heavy; screen, knob and power would still have to be made |

`shuffy sim` stays as it is, for app authors. The emulator does not change `software/`.

## What is pretend
| Part | How |
|---|---|
| Pins | module `lgpio`; the switch is GPIO23 |
| Display | module `spidev` + an SH1106 chip decoded from raw bytes, mounted upside down as on board rev 0.6 |
| Knob | module `evdev`, one event per detent, only if `config.txt` loads the overlay |
| Power | knob or GPIO24 keeps the power on; GPIO24 comes from `config.txt`; touching it wrongly cuts the power |
| systemd | what `shuffy.service` says: program, restart, watchdog; then the real `shuffy-latch` hook |
| Music | a silent MPD with a few songs |

Firmware = a `software/` folder. Its own `shuffy.service` says which program starts, so a new start program needs no change here.

## Parts
- **Device**: one background process, no window, asleep when nothing happens. Listens on 127.0.0.1 with a secret token.
- **Window**: a separate program that connects to it (pygame). Scroll over the dial = turn, mouse button = the switch itself, so holds work.
- **`emu` command**: every action is a word; `emu do` runs several in one go and prints the screen as a few lines of text. A picture is written as a file only when asked for.

## Not proven by it
Linux start-up, the installer, app sandboxing, real radios, sound, and the Pi's speed.

## Limits
- Python 3.11 or newer. Needs `luma.oled` and `pygame-ce`, put in a folder of their own on first use.
- Idle: under 1 % of one core and under 150 MB for everything together, window included (target).
- Windows has no Unix sockets in Python and no `killpg`; a small layer supplies them to the firmware.
