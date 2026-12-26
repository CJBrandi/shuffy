"""The device: one background process that is the shuffy. Windows and commands connect to it.

It owns the board, the display chip, the pretend MPD and the firmware's process, and does
what systemd does for the firmware. Everything waits on events: when nothing happens, it sleeps.
"""

import asyncio
import base64
import json
import os
import secrets
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
from collections import deque
from dataclasses import replace
from pathlib import Path

from . import firmware, music, paths, radios, sound
from .board import BUTTON, LATCH, OLED_RESET, Board
from .bus import Bus
from .guest.layer import pi_pace
from .mpd import OS_OUTPUTS, PretendMpd, Settings
from .oled import SH1106

LATCH_S = 1.0           # from power to config.txt being applied ("a second or three" on the real one)
BOOT_S = 0.5            # Linux. About 20 s on the real one
BOUNCE_S = 0.0015       # the switch's contact opens and closes once more after this long, and is quiet after twice that
DETENT_S = 0.004        # between two detents of a fast turn
MEMORY_MB = 290         # what a Pi Zero 2 W has for Shuffy's programs. ESTIMATED: 512, less about 96 for graphics and
                        # kernel, less about 126 for Linux, MPD, NetworkManager and BlueZ. Its slow swap is left out
FRAME_S = 0.02          # pictures are sent to windows at most this often
LONELY_S = 30 * 60      # without any window or command for this long, the device ends itself
GUEST = paths.PACKAGE / "guest"
LAYER = paths.WINDOWS or bool(os.environ.get("SHUFFY_EMU_LAYER"))
BREAKS = {**radios.BREAKS, **sound.BREAKS, "mpd": "MPD is not running", "card": "the card is full"}
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if paths.WINDOWS else {}


def kill_tree(pid: int):
    """The power is gone: end a process and everything it started, at once."""
    if paths.WINDOWS:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, **NO_WINDOW)
        return
    listing = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True).stdout
    children: dict[int, list[int]] = {}
    for line in listing.splitlines():
        child, parent = map(int, line.split())
        children.setdefault(parent, []).append(child)
    todo, found = [pid], []
    while todo:
        found.append(todo.pop())
        todo += children.get(found[-1], [])
    for p in found:
        try:
            os.kill(p, signal.SIGKILL)
        except ProcessLookupError:
            pass


def guest(root: Path, port: int, token: str, mpd_port: int, bus: str, slow: float = 0) -> tuple[str, dict[str, str]]:
    """The Python and the environment for programs that run on the shuffy: its service, and what one types on it."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SHUFFY_", "PYTHON", "MallocStack"))}
    places = [str(GUEST / "layer"), str(root)]
    if paths.WINDOWS and sys.prefix != sys.base_prefix:     # a venv's python.exe there is only a launcher with another pid
        places += [p for p in sys.path if Path(p).name == "site-packages"]
    program = getattr(sys, "_base_executable", sys.executable) if paths.WINDOWS else sys.executable
    env |= {"SHUFFY_EMU": f"{port}:{token}", "SHUFFY_EMU_MPD": str(mpd_port), "PYTHONUNBUFFERED": "1",
            "PYTHONUTF8": "1", "PYTHONPATH": os.pathsep.join(places), "SHUFFY_EMU_CARD": str(paths.CARD),
            "SHUFFY_EMU_RUN": str(paths.RUN), "SHUFFY_EMU_ROOT": str(root), "SHUFFY_EMU_FLAGS": str(paths.FLAGS),
            "DBUS_SYSTEM_BUS_ADDRESS": bus}
    if slow:
        env["SHUFFY_EMU_SLOW"] = str(slow)
    for name in ("SHUFFY_EMU_LAYER", "SHUFFY_EMU_NO_COUNTER", "SHUFFY_CATALOG"):     # another app list, to try one before it is online
        if os.environ.get(name):
            env[name] = os.environ[name]
    return program, env


def alive(pid: int) -> bool:
    if paths.WINDOWS:       # os.kill(pid, 0) would end it there
        import ctypes
        kernel = ctypes.WinDLL("kernel32")
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(kernel.OpenProcess(0x100000, False, pid))      # SYNCHRONIZE
        if not handle:
            return False
        running = kernel.WaitForSingleObject(handle, 0) == 258      # WAIT_TIMEOUT
        kernel.CloseHandle(handle)
        return running
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def prepare_card():
    """What the installer and Linux have made before the firmware starts."""
    shutil.rmtree(paths.RUN, ignore_errors=True)
    music.fill(paths.CARD / "srv" / "music")
    (paths.CARD / "srv" / "shuffy").mkdir(exist_ok=True)       # the shared folder of apps
    for folder in (paths.RUN, paths.RUN / "memory", *(paths.CARD / f for f in ("etc", "var/lib", "var/tmp", "boot/firmware"))):
        folder.mkdir(parents=True, exist_ok=True)
    (paths.CARD / "etc" / "shuffy-device").touch()
    (paths.CARD / "etc" / "os-release").write_text(
        'PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\nNAME="Debian GNU/Linux"\nVERSION_ID="12"\nVERSION="12 (bookworm)"\n'
        'VERSION_CODENAME=bookworm\nID=debian\n', encoding="utf-8")


class Device:
    def __init__(self):
        self.token = secrets.token_hex(16)
        self.pi_speed, self.pi_exact, self._pi_second = True, True, 0.0
        self.board = Board(self._power, self.say)
        self.oled = SH1106()
        self.broken: set[str] = set()       # what `emu break` has broken. Stays so until it is mended
        self.bus = Bus(self.say)
        self.radios = radios.Radios(self.bus, self.say, self.broken)
        self.sound = sound.Sound(self.broken, lambda: self.radios.headphones() is not None)
        self.radios.on_change = self._radios_changed
        self.mpd = PretendMpd(say=self.say)
        self.radios.on_headphones_gone = self.mpd.check_output
        self.mpd.open = self.sound.open
        self.mpd.loudness = self._loudness
        self.bus_address = ""
        self.version = ""
        self.choice = False         # Shuffy OS and today's player are both in this firmware
        self.player = False         # start the player then
        self.state = "off"          # off, starting, running, stopped (firmware ended), halted (Linux is down, power still on)
        self.log: deque[str] = deque(maxlen=1000)
        self.logged = 0
        self.starts = 0             # times the firmware was started since power-on
        self._service: firmware.Service | None = None
        self._pins = firmware.Pins()
        self._life: asyncio.Task | None = None      # everything that happens while the power is on
        self._process: asyncio.subprocess.Process | None = None
        self._guest: asyncio.StreamWriter | None = None
        self._goal = ""             # "poweroff", "halt" or "reboot" once the firmware has asked for it
        self._shutdown = asyncio.Event()
        self._pinged = 0.0
        self.picture = self.oled.picture()
        self.pictures = 0           # counts changes
        self._stale = False
        self.changed = asyncio.Condition()
        self._presses = 0
        self._knob_by = None        # the connection that holds the knob
        self._turning = asyncio.Lock()
        self._clients = 0
        self._last_client = time.monotonic()
        self.done = asyncio.Event()
        self.port = self.mpd_port = 0

    # -- telling the world ---------------------------------------------------------
    def say(self, line: str):
        self.log.append(line)
        self.logged += 1
        try:
            self._file.write(line + "\n")
            self._file.flush()
        except (AttributeError, OSError, ValueError):
            pass
        self._notify()

    def _notify(self):
        async def tell():
            async with self.changed:
                self.changed.notify_all()
        asyncio.get_running_loop().create_task(tell())

    def _set_state(self, state: str):
        self.state = state
        self._notify()

    def _display_changed(self):
        if not self._stale:
            self._stale = True
            asyncio.get_running_loop().call_later(FRAME_S, self._look)

    def _look(self):
        self._stale = False
        picture = self.oled.picture()
        if picture != self.picture:
            self.picture = picture
            self.pictures += 1
            self._notify()

    # -- power -----------------------------------------------------------------------
    def _power(self, on: bool):
        if on:
            self.say("--- power on")
            self._life = asyncio.get_running_loop().create_task(self._live())
        else:
            self.say("--- power off")
            if self._life:
                self._life.cancel()
            self._end_process_now()
            self.mpd.stop(orderly=False)
            self.radios.stop()
            self.sound.reset()
            self.oled.reset()
            self._look()
            self._set_state("off")

    def _end_process_now(self):
        process, self._process = self._process, None
        if process and process.returncode is None:
            kill_tree(process.pid)
        self._guest = None

    async def _live(self):
        try:
            self._goal, self.starts = "", 0
            self._set_state("starting")
            if not self.version:
                self.say("no firmware is installed: nothing starts")
                return self._set_state("stopped")
            root = paths.FIRMWARE / self.version
            prepare_card()
            await asyncio.sleep(LATCH_S)
            self._service = firmware.read_service(root)
            named = self._service.module
            if self.choice:
                self._service.module = firmware.OS if not self.player else firmware.PLAYER if named == firmware.OS else named
            if self._service.module != named:
                what = "the old player" if self.player else "Shuffy OS"
                self._service.wants_mpd |= self.player      # it relied on its own shuffy.service for that; Shuffy OS starts MPD itself
                self.say(f"starting {what} ({self._service.module}). On a real shuffy, shuffy.service starts {named}")
            self._pins = firmware.read_config((root / "config.txt").read_text(encoding="utf-8"))
            if self._pins.latch:
                self.board.set_pin(LATCH, "out", 1, "config.txt")
            else:
                self.say("WARNING: config.txt does not set GPIO24: the power goes when you let go of the knob")
            await asyncio.sleep(BOOT_S)
            await self._start_linux(root)
            await self._run_service(root)
            if self._goal:
                await self._halt(root)
            else:
                self._set_state("stopped")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.say(f"emulator: {type(exc).__name__}: {exc}")
            self._set_state("stopped")

    def _settings(self, root: Path, name: str, older: str) -> Path:
        """Shuffy OS has sound settings of its own, next to those of today's player."""
        own = root / "etc" / name
        return own if self._service.module == firmware.OS and own.is_file() else root / "etc" / older

    async def _start_linux(self, root: Path):
        self.sound.reset(self._settings(root, "asound-os.conf", "asound.conf"))
        self.radios.start(paths.CARD)
        self._radios_changed()
        self.mpd.settings = self._mpd_settings(root)        # for emu status, until something starts it
        if self._service.wants_mpd and "mpd" not in self.broken:
            await self._start_mpd(root)

    def _mpd_settings(self, root: Path) -> Settings:
        file = self._settings(root, "mpd-os.conf", "mpd.conf.shuffy")
        return Settings.read(file.read_text(encoding="utf-8")) if file.is_file() else Settings([replace(o) for o in OS_OUTPUTS], "/srv/music/playlists")

    async def _start_mpd(self, root: Path):
        await self.mpd.start(paths.CARD, self._mpd_settings(root))

    def _loudness(self, device: str) -> str:
        pcm = self.sound.pcms.get(device)
        if pcm and pcm.control and pcm.control not in self.sound.levels:
            return " (no volume set yet)"
        level = self.sound.level(device)
        return " in silence" if level is None else f" at {level:.1f} dB" if device in self.sound.pcms and self.sound.pcms[device].control else ""

    def _radios_changed(self):
        self._flag("offline", not self.radios.online())
        self._notify()

    def _flag(self, name: str, on: bool):
        paths.FLAGS.mkdir(parents=True, exist_ok=True)
        if on:
            (paths.FLAGS / name).touch()
        else:
            (paths.FLAGS / name).unlink(missing_ok=True)

    async def _break(self, what: str, broken: bool) -> str:
        """Break something, or mend it. Returns its name."""
        names = {**{n.casefold(): n for n in BREAKS}, **{x.name.casefold(): x.name for x in (*radios.NETWORKS, *radios.GADGETS) if x.name}}
        key = what.strip().casefold()
        if key not in names:
            raise firmware.FirmwareError(f"{what!r} is not something to break. There is: {', '.join(names.values())}")
        if (key in self.broken) != broken:
            (self.broken.add if broken else self.broken.discard)(key)
            self.say(f"--- {'broken' if broken else 'mended'}: {names[key]}")
            if key == "card":
                self._flag("full", broken)
            elif key == "mpd" and self.state == "running":
                if broken:
                    self.mpd.stop()
                elif self._service.wants_mpd:
                    await self._start_mpd(paths.FIRMWARE / self.version)
            elif key in sound.BREAKS or key == "busy":
                self.mpd.check_output()
            self.radios.changed(key, broken)
        return names[key]

    def world(self) -> dict:
        r = self.radios
        return {
            "wifi": r.wifi_on, "network": r.network and r.network.name, "address": r.network and r.network.address, "online": r.online(),
            "networks": [{"name": n.name, "strength": n.strength, "password": n.password, "kind": {0: "open", radios.EAP: "needs a user name"}.get(
                n.rsn, "password"), "answers": n.answers, "there": n.name.casefold() not in self.broken} for n in radios.NETWORKS],
            "bluetooth": [{"name": g.name, "paired": g.address in r.paired, "connected": g.address in r.connected, "answers": g.answers,
                           "there": g.name.casefold() not in self.broken} for g in radios.GADGETS],
            "host": r.hostname(), "levels": {c: v for c, v in self.sound.levels.items()}, "outputs": [
                {"name": o.name, "on": o.on, "loudness": self._loudness(o.device).strip()} for o in self.mpd.settings.outputs],
            "mpd": self.mpd.running, "broken": sorted(self.broken), "breaks": BREAKS, "card": str(paths.CARD)}

    async def _run_service(self, root: Path):
        s = self._service
        while not self._goal:
            self._shutdown.clear()
            code = await self._run_once(root, s)
            if self._goal:
                return
            self.say(f"--- the firmware ended (code {code})")
            if not s.restart or code == 0:
                return
            self._set_state("starting")
            try:
                await asyncio.wait_for(self._shutdown.wait(), s.restart_s)
            except TimeoutError:
                pass

    async def _run_once(self, root: Path, s: firmware.Service) -> int:
        program, env = guest(root, self.port, self.token, self.mpd_port, self.bus_address, await self._slow())
        env |= s.environment
        if s.state:
            env["STATE_DIRECTORY"] = str(paths.CARD / "var" / "lib" / s.state)
            Path(env["STATE_DIRECTORY"]).mkdir(parents=True, exist_ok=True)
        self.starts += 1
        self._process = process = await asyncio.create_subprocess_exec(
            program, str(GUEST / "start.py"), s.module, cwd=root, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, limit=1 << 20,
            **(NO_WINDOW if paths.WINDOWS else {"start_new_session": True}))
        self._pinged = 0.0
        self._set_state("running")
        reading = asyncio.create_task(self._read_output(process))
        watching = asyncio.create_task(self._watchdog(process, s.watchdog_s)) if s.watchdog_s else None
        stopping = asyncio.create_task(self._stop_when_asked(process, s.stop_s))
        memory = asyncio.create_task(self._watch_memory()) if self.pi_speed else None
        try:
            code = await process.wait()
            kill_group(process.pid)         # systemd ends what the service leaves behind
            await asyncio.wait([reading], timeout=1)
            return code
        finally:
            for task in (reading, watching, stopping, memory):
                if task:
                    task.cancel()

    async def _read_output(self, process):
        while True:
            try:
                raw = await process.stdout.readline()
            except ValueError:
                continue        # a line of more than 1 MB
            if not raw:
                return
            self.say(raw.decode("utf-8", "replace").rstrip()[:2000])

    def _first_speed(self):
        """What was chosen, or else that of a Pi, if this computer can do it well."""
        self.pi_exact = pi_pace.exact()
        try:
            self.pi_speed = (paths.HOME / "speed").read_text(encoding="utf-8") != "full"
        except OSError:
            self.pi_speed = os.environ.get("SHUFFY_EMU_SPEED", "pi" if self.pi_exact else "full") != "full"
        if not self.pi_exact:
            self.say("--- this Mac does not count instructions, so Pi speed is inexact here: often much slower than a Pi, and quick clicks get lost. "
                     + ("It was chosen; emu speed full ends it" if self.pi_speed else "Running at full speed; emu speed pi tries it anyway"))

    async def _slow(self) -> float:
        """What a Pi computes in a second, or 0 for as fast as this computer."""
        if self.pi_speed and not self._pi_second:
            self._pi_second = await asyncio.to_thread(pi_pace.measure)
            if not self._pi_second:
                self.pi_speed = False
                self.say("--- this computer does not tell how much a program computes: full speed, and no limit for memory")
        return self._pi_second if self.pi_speed else 0

    def memory(self) -> dict[int, int]:
        """Bytes of each program of the shuffy, as they say themselves."""
        found = {}
        for note in (paths.RUN / "memory").glob("*"):
            try:
                size = int(note.read_text() or 0)
                if alive(int(note.name)):
                    found[int(note.name)] = size
                else:
                    note.unlink(missing_ok=True)
            except (OSError, ValueError):
                pass
        return found

    async def _watch_memory(self):
        while True:
            await asyncio.sleep(0.5)
            used = self.memory()
            if sum(used.values()) >> 20 > MEMORY_MB:
                biggest = max(used, key=used.get)
                self.say(f"--- out of memory: Shuffy's programs use {sum(used.values()) >> 20} MB, and a Pi has about {MEMORY_MB} MB for them. "
                         f"Ending the biggest one ({used[biggest] >> 20} MB), as Linux would")
                try:
                    os.kill(biggest, getattr(signal, "SIGKILL", signal.SIGTERM))
                except OSError:
                    pass

    async def _watchdog(self, process, seconds: float):
        while True:
            wait = self._pinged + seconds - time.monotonic() if self._pinged else seconds
            if wait <= 0:
                self.say(f"--- watchdog: no sign of life for {seconds:.0f} s, starting it again")
                kill_tree(process.pid)
                return
            await asyncio.sleep(wait)

    async def _stop_when_asked(self, process, seconds: float):
        await self._shutdown.wait()
        if paths.WINDOWS:
            self._tell_guest(stop=1)
        else:
            process.terminate()
        await asyncio.sleep(seconds)
        self.say(f"--- the firmware did not stop within {seconds:.0f} s")
        kill_tree(process.pid)

    async def _halt(self, root: Path):
        """systemd's last step: run the hook. Then nothing holds the power but the pins and the knob."""
        self._end_process_now()
        self.mpd.stop()
        self.radios.stop()
        self._set_state("halted")
        if self._goal == "reboot":
            self.say("--- reboot: GPIO24 falls")
            self.board.set_pin(LATCH, "in", 0, "reset")
            if self.board.powered:      # the knob is held
                self.oled.reset()
                self._look()
                self._life = asyncio.get_running_loop().create_task(self._live())
            return
        hook = root / "etc" / "shuffy-latch"
        shell = shutil.which("sh") or next(
            (p for p in (r"C:\Program Files\Git\bin\sh.exe",) if os.path.exists(p)), None)
        if not hook.is_file():
            self.say("WARNING: no etc/shuffy-latch: nothing switches the power off")
        elif not shell:
            self.say("(no sh on this computer: the shutdown hook was not run, its effect is assumed)")
            self.board.set_pin(LATCH, "out", 0, "shutdown hook")
        else:
            await self._run_hook(shell, hook)
        if self.board.powered:
            self.say("--- Linux is down. The power goes when the knob is let go" if not self.board.latch
                     else "WARNING: Linux is down but GPIO24 is still high: the power stays on")

    async def _run_hook(self, shell: str, hook: Path):
        folder = Path(tempfile.mkdtemp(prefix="shuffy-hook-"))
        try:
            pinctrl = folder / "pinctrl"
            quoted = " ".join("'" + p.replace("\\", "/").replace("'", "'\\''") + "'" for p in (sys.executable, str(GUEST / "command.py")))
            pinctrl.write_text(f'#!/bin/sh\nexec {quoted} pinctrl "$@"\n', encoding="utf-8", newline="\n")
            pinctrl.chmod(0o755)
            env = {**os.environ, "SHUFFY_EMU": f"{self.port}:{self.token}", "SHUFFY_PINCTRL": str(pinctrl),
                   "SHUFFY_RASPI_GPIO": "/nonexistent"}
            process = await asyncio.create_subprocess_exec(shell, str(hook), self._goal, env=env, stdin=subprocess.DEVNULL,
                                                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **NO_WINDOW)
            out, _ = await process.communicate()
            self.say(out.decode("utf-8", "replace").strip() or f"shutdown hook ended with code {process.returncode}")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    # -- the firmware's side ------------------------------------------------------------
    def _level(self, pin: int) -> int:
        if pin == BUTTON:
            return int(self.board.knob)
        return self.board.pins.get(pin, ("in", 0))[1]

    def _tell_guest(self, **message):
        if self._guest:
            self._guest.write(json.dumps(message).encode() + b"\n")

    async def _serve_guest(self, reader, writer):
        self._guest = writer
        writer.write(json.dumps({"levels": {BUTTON: self._level(BUTTON), LATCH: self._level(LATCH)},
                                 "spi": self._pins.spi, "encoder": self._pins.encoder}).encode() + b"\n")
        while True:
            kind, size = struct.unpack(">cI", await reader.readexactly(5))
            content = await reader.readexactly(size)
            if self._guest is not writer:
                return              # the power went meanwhile
            if kind == b"S":
                if self.board.pins.get(OLED_RESET, ("in", 0))[1]:      # held in reset, the chip hears nothing
                    self.oled.write(content[0], content[1:])
                    self._display_changed()
                continue
            message = json.loads(content)
            if "pin" in message:
                pin, mode, level = message["pin"]
                if pin == OLED_RESET and not level:
                    self.oled.reset()
                    self._display_changed()
                self.board.set_pin(pin, mode, level, "firmware")
            elif "notify" in message:
                if message["notify"] in ("WATCHDOG=1", "READY=1"):
                    self._pinged = time.monotonic()

    async def _command(self, argv: list[str], size: int) -> tuple[int, str]:
        """systemctl, pinctrl and the like. Returns exit code and text."""
        name, words = argv[0], argv[1:]
        verb = name if name in ("poweroff", "reboot") else next((w for w in words if not w.startswith("-")), "")
        if name in ("systemctl", "poweroff", "reboot"):
            if verb in ("poweroff", "halt", "reboot"):
                self.say(f"--- {verb} asked for")
                self._goal = verb
                self._shutdown.set()
            elif any(w in ("mpd", "mpd.service") for w in words):
                return await self._mpd_service(verb)
            return 0, ""
        if name == "aplay":
            return self.sound.aplay(words, size)
        if name == "amixer":
            before = dict(self.sound.levels)
            answer = self.sound.amixer(words)
            if before != self.sound.levels:
                self._notify()
            return answer
        if name in ("pinctrl", "raspi-gpio"):
            words = [w for w in words if w != "set"]
            if words and words[0] == "24" and "op" in words:
                self.board.set_pin(LATCH, "out", int("dh" in words), "shutdown hook" if self.state == "halted" else "firmware")
            return 0, ""
        self.say(f"(the emulator has no {name}: {' '.join(argv)})")
        return 1, f"{name}: not in the emulator\n"

    async def _mpd_service(self, verb: str) -> tuple[int, str]:
        if verb in ("is-active", "status"):
            return (0, "active\n") if self.mpd.running else (3, "inactive\n")
        if verb in ("stop", "restart"):
            self.mpd.stop()
        if verb in ("start", "restart"):
            if "mpd" in self.broken:
                return 1, "Job for mpd.service failed because the control process exited with error code.\n"
            await self._start_mpd(paths.FIRMWARE / self.version)
        return 0, ""

    # -- windows and commands --------------------------------------------------------------
    def status(self) -> dict:
        return {"state": self.state, "firmware": self.version, "battery": self.board.battery, "knob": self.board.knob,
                "latch": self.board.latch, "starts": self.starts, "music": self.mpd.state, "song": self.mpd.title(),
                "volume": self.mpd.volume, "pictures": self.pictures, "choice": self.choice, "player": self.player,
                "network": self.radios.network and self.radios.network.name, "headphones": next(
                    (g.name for g in radios.GADGETS if g.address in self.radios.connected[-1:]), None),
                "sound": next((f"{o.name}{self._loudness(o.device)}" for o in self.mpd.settings.outputs if o.on), "no output"),
                "mixer": self.mpd.has_volume(), "pi_speed": self.pi_speed, "pi_exact": self.pi_exact,
                "memory": sum(self.memory().values()) >> 20 if self.pi_speed else None, "memory_limit": MEMORY_MB, "broken": sorted(self.broken)}

    def _knob(self, pressed: bool, by):
        if pressed == self.board.knob:
            return
        self._knob_by = by if pressed else None
        self.board.set_knob(pressed)
        self._tell_guest(level=[BUTTON, int(pressed)])
        self._presses += 1
        for i, level in ((1, not pressed), (2, pressed)):
            asyncio.get_running_loop().call_later(i * BOUNCE_S, self._bounce, self._presses, int(level))
        self._notify()

    def _bounce(self, press: int, level: int):
        """There is no capacitor on the switch: the firmware has to filter this."""
        if press == self._presses:
            self._tell_guest(level=[BUTTON, level])

    async def _turn(self, steps: int):
        async with self._turning:
            for _ in range(abs(steps)):
                self._tell_guest(turn=1 if steps > 0 else -1)
                await asyncio.sleep(DETENT_S)

    async def use(self, name: str):
        """Change the firmware, like swapping the card: power away, card in, on again if it was on."""
        was_on = self.board.powered
        self.board.set_battery(False)
        self.version = name
        self.choice = firmware.has_choice(paths.FIRMWARE / name)
        (paths.HOME / "current").write_text(name, encoding="utf-8")
        self.say(f"--- firmware {name}")
        self.board.set_battery(True)
        if was_on:
            await self.switch_on()

    async def switch_on(self):
        """Hold the knob until GPIO24 has taken over, as a person does."""
        if not self.board.powered:
            self._knob(True, None)
            await asyncio.sleep(LATCH_S + 0.2)
            end = time.monotonic() + 10         # a slow computer needs longer. Firmware that never takes over loses the power
            while self.state == "starting" and not self.board.latch and time.monotonic() < end:
                await asyncio.sleep(0.02)
            self._knob(False, None)

    async def _op(self, m: dict, by) -> dict:
        op = m["op"]
        if op == "status":
            return self.status()
        if op == "knob":
            self._knob(bool(m["pressed"]), by)
        elif op == "turn":
            await self._turn(max(-1000, min(1000, int(m["steps"]))))
        elif op == "on":
            await self.switch_on()
        elif op == "battery":
            self.board.set_battery(bool(m["there"]))
            self._notify()
        elif op == "picture":       # at once, or when it is no longer number `after`
            if m.get("after") is not None:
                try:
                    async with asyncio.timeout(float(m["timeout"])), self.changed:
                        await self.changed.wait_for(lambda: self.pictures != m["after"])
                except TimeoutError:
                    pass
            return {"number": self.pictures, "picture": base64.b64encode(self.picture).decode(), "state": self.state}
        elif op == "log":
            return {"lines": list(self.log)[-int(m["lines"]):]}
        elif op == "load":
            name = await asyncio.to_thread(firmware.install, str(m["source"]))
            await self.use(name)
            return {"firmware": name}
        elif op == "use":
            name = firmware.find(str(m["name"]))
            await self.use(name)
            return {"firmware": name}
        elif op == "boot":
            if not self.choice:
                raise firmware.FirmwareError("this firmware has only one program to start")
            self.player = bool(m["player"])
            (paths.HOME / "player").write_text(str(int(self.player)), encoding="utf-8")
            await self.use(self.version)
        elif op == "speed":
            self.pi_speed = bool(m["pi"])
            (paths.HOME / "speed").write_text("pi" if self.pi_speed else "full", encoding="utf-8")
            if self.version:
                await self.use(self.version)
        elif op == "remove":
            name = firmware.find(str(m["name"]))
            if name == self.version:
                raise firmware.FirmwareError(f"{name} is in use")
            firmware.remove(name)
            return {"firmware": name}
        elif op == "versions":
            return {"versions": firmware.versions(), "current": self.version}
        elif op == "stop":
            self.done.set()
        elif op == "command":
            code, text = await self._command([str(a) for a in m["argv"]], int(m.get("size", 0)))
            return {"code": code, "text": text}
        elif op == "guest_ports":
            return {"port": self.port, "mpd": self.mpd_port, "bus": self.bus_address, "slow": await self._slow()}
        elif op in ("break", "mend"):
            return {"what": await self._break(str(m["what"]), op == "break")}
        elif op == "world":
            return self.world()
        else:
            raise ValueError(f"unknown op {op!r}")
        return {}

    async def _watch(self, writer):
        """Everything a window needs, as it happens. Pictures in between are skipped."""
        picture, logged, status = -1, max(0, self.logged - 200), None
        while True:
            out = []
            if picture != self.pictures:
                picture = self.pictures
                out.append({"picture": base64.b64encode(self.picture).decode()})
            if logged != self.logged:
                out.append({"log": list(self.log)[-(self.logged - logged):]})
                logged = self.logged
            now = {k: v for k, v in self.status().items() if k != "pictures"}
            if status != now:
                status = now
                out.append({"status": now, "versions": firmware.versions()})
            if out:
                writer.write("".join(json.dumps(o) + "\n" for o in out).encode())
                await writer.drain()
            else:
                async with self.changed:
                    if picture == self.pictures and logged == self.logged:
                        await self.changed.wait()

    async def serve(self, reader, writer):
        client = False
        try:
            async with asyncio.timeout(5):
                first = json.loads(await reader.readline())
            if not isinstance(first, dict) or not secrets.compare_digest(str(first.get("token", "")), self.token):
                return
            if first["op"] == "guest":
                return await self._serve_guest(reader, writer)
            if first["op"] != "command":
                client = True
                self._clients += 1
            if first["op"] == "watch":
                watching = asyncio.create_task(self._watch(writer))
                await reader.read()         # until the window closes
                watching.cancel()
                return
            m = first
            while m:
                try:
                    answer = await self._op(m, writer)
                except (firmware.FirmwareError, KeyError, ValueError, TypeError, OSError, subprocess.SubprocessError) as exc:
                    answer = {"error": str(exc) if isinstance(exc, firmware.FirmwareError) else f"{type(exc).__name__}: {exc}"}
                writer.write(json.dumps(answer).encode() + b"\n")
                await writer.drain()
                line = await reader.readline()
                m = json.loads(line) if line else None
        except (ConnectionError, asyncio.IncompleteReadError, TimeoutError, ValueError, KeyError):
            pass
        finally:
            if self._knob_by is writer:     # whoever held the knob is gone: let go
                self._knob(False, None)
            if self._guest is writer:
                self._guest = None
            if client:
                self._clients -= 1
                self._last_client = time.monotonic()
            writer.close()

    async def _leave_when_lonely(self):
        while True:
            await asyncio.sleep(60)
            if not self._clients and time.monotonic() - self._last_client > LONELY_S:
                self.done.set()

    async def run(self):
        paths.HOME.mkdir(parents=True, exist_ok=True)
        self._file = open(paths.LOG, "w", encoding="utf-8")
        server = await asyncio.start_server(self.serve, "127.0.0.1", 0, limit=1 << 20)
        self.port = server.sockets[0].getsockname()[1]
        await self.mpd.reserve()
        self.mpd.stop(orderly=False)
        self.mpd_port = self.mpd.port
        for flag in ("offline", "full"):
            self._flag(flag, False)
        bus = await self._open_bus()
        self._first_speed()
        try:
            name = (paths.HOME / "current").read_text(encoding="utf-8")
            if name in firmware.versions():
                self.version, self.choice = name, firmware.has_choice(paths.FIRMWARE / name)
            self.player = (paths.HOME / "player").read_text(encoding="utf-8") == "1"
        except OSError:
            pass
        new = paths.DEVICE.with_suffix(f".{os.getpid()}")
        with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump({"port": self.port, "token": self.token, "pid": os.getpid()}, f)
        os.replace(new, paths.DEVICE)
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                asyncio.get_running_loop().add_signal_handler(sig, self.done.set)
            except NotImplementedError:     # Windows
                signal.signal(sig, lambda *_: self.done.set())
        lonely = asyncio.create_task(self._leave_when_lonely())
        await self.done.wait()
        lonely.cancel()
        self.board.set_battery(False)
        await asyncio.sleep(0.05)
        bus.unlink(missing_ok=True)
        paths.DEVICE.unlink(missing_ok=True)

    async def _open_bus(self) -> Path:
        """The socket of the system bus. Short, because a Mac allows 103 letters, and only for this user."""
        folder = Path(tempfile.gettempdir()) / f"shuffy-emu-{os.getuid() if hasattr(os, 'getuid') else 'bus'}"
        folder.mkdir(mode=0o700, exist_ok=True)
        if hasattr(os, "getuid") and (folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o77):
            raise PermissionError(f"somebody else can open {folder}")
        path = folder / f"bus-{os.getpid()}"
        path.unlink(missing_ok=True)
        if LAYER:       # as in guest/layer/unixlike.py: a file with a port and a secret
            secret = secrets.token_bytes(16)

            async def serve(reader, writer):
                try:
                    if (await reader.readexactly(20))[:16] == secret:
                        return await self.bus.serve(reader, writer)
                except (ConnectionError, asyncio.IncompleteReadError):
                    pass
                writer.close()
            server = await asyncio.start_server(serve, "127.0.0.1", 0)
            path.write_bytes(struct.pack("!H", server.sockets[0].getsockname()[1]) + secret)
        else:
            await asyncio.start_unix_server(self.bus.serve, str(path))
        self.bus_address = "unix:path=" + "".join(c if c.isascii() and (c.isalnum() or c in "-_/.*") else "".join(
            f"%{b:02x}" for b in c.encode()) for c in str(path))
        return path


def kill_group(pid: int):
    if not paths.WINDOWS:
        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def main():
    asyncio.run(Device().run())


if __name__ == "__main__":
    main()
