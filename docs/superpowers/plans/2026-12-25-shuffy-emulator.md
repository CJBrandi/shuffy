# shuffy emulator Implementation Plan

> Executed inline by the chat that wrote it, test first where the behaviour is logic.

**Goal:** run unmodified shuffy firmware on pretend hardware, on Mac and Windows, for people and AI agents.
**Architecture:** an asyncio device process owns board, chip, MPD and the firmware process; window and `emu` are clients over 127.0.0.1.
**Tech Stack:** Python 3.11+, luma.oled (used by the firmware), pygame-ce (window only).
**Spec:** docs/superpowers/specs/2026-12-25-shuffy-emulator-design.md

## Global Constraints
- Nothing in `software/` changes. The device process imports only the standard library.
- Everything listens on 127.0.0.1 and needs the token.
- State lives in `~/.shuffy-emulator` or `$SHUFFY_EMU_HOME`; two homes = two emulators.

## Review Focus
1. The client dies while holding the knob: the knob comes up.
2. A broken firmware package is loaded: refused, the old one stays.
3. An app is frozen when the power is cut: no process is left behind.
4. A zip tries to write outside its folder: refused.
5. Firmware claims GPIO24: the power really goes, and the log says why.

## Tasks (all under `emulator/`)
1. `oled.py`, `board.py`, `mpd.py` with unit tests: chip decoding against luma itself, power rules, MPD against the firmware's own client.
2. `firmware.py`: install from folder, zip, git; validate; read the service file and `config.txt`.
3. `guest/`: `lgpio`, `spidev`, `evdev`, start program, Windows layer (can be forced on for tests elsewhere).
4. `device.py`, `client.py`: process, restart, watchdog, shutdown hook, protocol.
5. `cli.py`, `reader.py` (screen to text), `png.py`.
6. `window.py`.
7. End-to-end tests: today's player; the new OS once it can start on hardware. Measure idle load. README.
