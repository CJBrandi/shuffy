"""The `emu` command. Made to cost an AI agent little: one call does many steps, answers are a few words."""

import shlex
import subprocess
import sys
import time
from pathlib import Path

from . import client, paths, reader

HELP = """emu                       open the window
emu load <folder|zip|git:ref>   install firmware and start it   (no argument: the same source again)
emu boot os|player        start Shuffy OS (as long as the firmware has it) or today's player
emu speed pi|full         as slow and with as little memory as a Pi Zero 2 W (estimated), or as this computer
emu use <version> | versions | remove <version>
emu do <step>, <step>, ...      steps in one go, then the screen as text. Stops at the first failure (exit 1)
emu <step>                      a single step
emu shuffy <words>              the shuffy command, as if typed on the device: install, remove, list, run, logs, status ...
emu start | stop                the emulator itself, without a window

steps
  on                  switch on, as with the knob, and wait for a picture
  turn <n>            detents, + is clockwise
  click [n]           click n times
  hold <seconds>      hold the knob
  press | release     the knob, within one `do`
  wait [seconds]      until the screen stays still for 0.5 s, 1 s at Pi speed (at most 5 s)
  wait "text" [s]     until this text is on the screen (at most 10 s, or it fails)
  sleep <seconds>
  see                 the screen as text; [x] is highlighted
  shot [file.png]     the screen as a small picture
  battery out|in      pull the battery out, put it back
  status              power, firmware, music
  world               networks with passwords, headphones, volume, and what can be broken
  break <what>        e.g. break "Home", break "Pocket Buds", break mpd, break internet
  mend <what>
  log [n]             last n lines (10) of the firmware and the emulator

example:  emu do on, turn 2, click, wait "Wi-Fi", see"""

STILL_S = 0.5             # longer than the firmware waits for a second click
STILL_PI_S = 1.0          # at the speed of a Pi, it may compute for a while before the screen changes


class Usage(Exception):
    pass


def _words(text: str) -> list[str]:
    lexer = shlex.shlex(text, posix=True, punctuation_chars=",")
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        raise Usage(f"a quote is missing in {text!r}") from None


def split(words: list[str]) -> list[list[str]]:
    """Steps are separated by commas at the end of a word."""
    if len(words) == 1:
        words = _words(words[0])
    else:       # quotes the shell has left, as in: emu do on, 'wait "Wi-Fi"'
        words = [w for word in words for w in (_words(word) if '"' in word else [word])]
    steps: list[list[str]] = [[]]
    for word in words:
        ends = word.endswith(",")
        word = word[:-1] if ends else word
        if word:
            steps[-1].append(word)
        if ends:
            steps.append([])
    return [s for s in steps if s]


def _number(text: str, low: float, high: float) -> float:
    try:
        value = float(text)
    except ValueError:
        raise Usage(f"{text!r} is not a number") from None
    if not low <= value <= high:
        raise Usage(f"{text} must be from {low:g} to {high:g}")
    return value


class Session:
    def __init__(self, c: client.Client):
        self.c = c
        self.told = False       # has the last step already said what the screen shows?

    def run(self, step: list[str]):
        method = getattr(self, f"do_{step[0].lower()}", None)
        if method is None:
            raise Usage(f"unknown step {step[0]!r}. See: emu help")
        self.told = False
        try:
            method(*step[1:])
        except TypeError as exc:
            if "positional argument" in str(exc):
                raise Usage(f"wrong number of words for {step[0]!r}. See: emu help") from None
            raise

    def do_on(self):
        if self.c.ask("status")["state"] == "running":
            return
        self.c.ask("on")
        self.first_picture()

    def first_picture(self):
        number, picture, _ = self.c.picture()
        end = time.monotonic() + 40
        while not any(picture):
            if time.monotonic() > end:
                raise client.EmulatorError("it is on, but the screen stays dark. See: emu log")
            number, picture, state = self.c.picture(number, 1)
            if state in ("off", "stopped"):
                raise client.EmulatorError(f"it is {state}. See: emu log")
        self.do_wait()

    def do_turn(self, steps):
        self.c.ask("turn", steps=int(_number(steps, -1000, 1000)))

    def do_click(self, times="1"):
        for i in range(int(_number(times, 1, 100))):
            if i:
                time.sleep(0.08)
            self.do_hold("0.12")

    def do_hold(self, seconds):
        seconds = _number(seconds, 0, 60)
        self.do_press()
        time.sleep(seconds)
        self.do_release()

    def do_press(self):
        self.c.ask("knob", pressed=True)

    def do_release(self):
        self.c.ask("knob", pressed=False)

    def do_sleep(self, seconds):
        time.sleep(_number(seconds, 0, 600))

    def do_wait(self, text=None, limit=None):
        if text is None or (limit is None and text.replace(".", "", 1).isdigit()):
            end = time.monotonic() + (_number(text, 0, 600) if text else 5)
            still = STILL_PI_S if self.c.ask("status")["pi_speed"] else STILL_S
            number, _, _ = self.c.picture()
            while (left := end - time.monotonic()) > 0:
                new, _, _ = self.c.picture(number, min(still, left))
                if new == number:
                    return
                number = new
            return
        end = time.monotonic() + (_number(limit, 0, 600) if limit else 10)
        number, picture, _ = self.c.picture()
        while text.lower() not in "\n".join(lines := reader.read(picture)).lower():
            if (left := end - time.monotonic()) <= 0:
                raise client.EmulatorError(f"{text!r} did not appear. On the screen: {' | '.join(lines) or '(no text)'}")
            number, picture, _ = self.c.picture(number, left)

    def do_see(self):
        self.told = True
        _, picture, state = self.c.picture()
        lines = reader.read(picture)
        if lines:
            print("\n".join(lines))
        else:
            print(f"(dark; {state})" if not any(picture) else "(a picture without readable text: emu shot)")

    def do_blocks(self):
        self.told = True
        print(reader.blocks(self.c.picture()[1]))

    def do_shot(self, file=None):
        self.told = True
        path = Path(file).absolute() if file else paths.HOME / "shot.png"
        path.write_bytes(reader.png(self.c.picture()[1]))
        print(path)

    def do_battery(self, where):
        if where not in ("in", "out"):
            raise Usage("battery in, or battery out")
        self.c.ask("battery", there=where == "in")

    def do_status(self):
        self.told = True
        s = self.c.ask("status")
        extra = [x for x, on in (("battery out", not s["battery"]), ("knob pressed", s["knob"]), (f"started {s['starts']} times", s["starts"] > 1)) if on]
        music = f"music {s['music']}" + (f" '{s['song']}'" if s["song"] else "") + (f" at {s['volume']}" if s["mixer"] else f" on {s['sound']}")
        if s["state"] == "running":
            extra = [f"Wi-Fi {s['network'] or 'none'}", *([f"headphones {s['headphones']}"] if s["headphones"] else []), *extra]
        extra += [f"Pi speed, {s['memory']} of {s['memory_limit']} MB" if s["pi_speed"] else "full speed"]
        extra += [f"broken: {', '.join(s['broken'])}"] if s["broken"] else []
        print(", ".join([s["state"], f"firmware {s['firmware'] or 'none'}", *([music] if s["state"] == "running" else []), *extra]))

    def do_break(self, what):
        self.c.ask("break", what=what)

    def do_mend(self, what):
        self.c.ask("mend", what=what)

    def do_world(self):
        self.told = True
        w = self.c.ask("world")
        away = lambda x: "" if x["there"] else ", broken"
        print("Wi-Fi " + ("off" if not w["wifi"] else f"connected to {w['network']} ({w['address']}{'' if w['online'] else ', no internet'})"
                          if w["network"] else "not connected") + f", the shuffy is called {w['host']}")
        for n in w["networks"]:
            how = f"password {n['password']}" if n["kind"] == "password" else n["kind"]
            print(f"  {n['name'] or '(hidden)'}: {n['strength']}%, {how}{'' if n['answers'] else ', too far away'}{away(n)}")
        print("Bluetooth")
        for g in w["bluetooth"]:
            how = "connected" if g["connected"] else "paired" if g["paired"] else "new"
            print(f"  {g['name']}: {how}{'' if g['answers'] else ', never answers'}{away(g)}")
        print("Sound: " + ", ".join(f"{o['name']} {'on' if o['on'] else 'off'} {o['loudness']}".strip() for o in w["outputs"])
              + ("" if w["mpd"] else " (MPD is not running)"))
        print("Broken: " + (", ".join(w["broken"]) or "nothing"))
        print("To break, besides these names: " + "; ".join(f"{k} ({v})" for k, v in w["breaks"].items()))
        print(f"Card: {w['card']}")

    def do_log(self, lines="10"):
        self.told = True
        print("\n".join(self.c.ask("log", lines=int(_number(lines, 1, 1000)))["lines"]) or "(empty)")


def _load(c: client.Client, words: list[str]):
    from . import firmware
    if words:
        source = words[0] if words[0].startswith("git:") else str(Path(words[0]).expanduser().resolve())
    else:
        current = c.ask("versions")["current"]
        source = firmware.source(current) if current else str(paths.BUNDLED)
    print("firmware", c.ask("load", source=source)["firmware"])


def ready() -> tuple[client.Client, bool]:
    """A client of a running device that has some firmware. Also: was the device started now?"""
    started = client.start()
    c = client.Client()
    if not c.ask("versions")["current"]:
        c.ask("load", source=str(paths.BUNDLED))
    return c, started


def _shuffy(c: client.Client, words: list[str]) -> int:
    """What a person types on the shuffy over SSH. So it must be on."""
    from . import device
    s = c.ask("status")
    if s["state"] != "running":
        raise client.EmulatorError(f"the shuffy is {s['state']}: nobody can type on it. First: emu do on")
    root = paths.FIRMWARE / s["firmware"]
    if not (root / "shuffy" / "cli.py").is_file():
        raise client.EmulatorError("this firmware has no shuffy command")
    ports, token = c.ask("guest_ports"), client.token()
    program, env = device.guest(root, ports["port"], token, ports["mpd"], ports["bus"], ports["slow"])
    return subprocess.run([program, "-m", "shuffy.cli", *words], env=env).returncode


def run(argv: list[str]) -> int:
    if not argv:
        from .window import main as window
        return window()
    word, rest = argv[0], argv[1:]
    if word in ("help", "-h", "--help"):
        print(HELP)
        return 0
    if word == "stop":
        if client.running():
            with client.Client() as c:
                c.ask("stop")
            end = time.monotonic() + 10
            while paths.DEVICE.exists() and time.monotonic() < end:     # the next command must not meet the old one
                time.sleep(0.02)
        return 0
    client.start()
    if word == "load":
        with client.Client() as c:
            _load(c, rest)
            s = Session(c)
            c.ask("on")
            s.first_picture()
            s.do_see()
        return 0
    c, _ = ready()
    with c:
        if word == "start":
            return 0
        if word == "shuffy":
            return _shuffy(c, rest)
        if word == "versions":
            v = c.ask("versions")
            print("\n".join(("* " if name == v["current"] else "  ") + name for name in v["versions"]))
        elif word == "boot":
            if rest not in (["os"], ["player"]):
                raise Usage("emu boot os, or emu boot player")
            c.ask("boot", player=rest == ["player"])
            s = Session(c)
            c.ask("on")
            s.first_picture()
            s.do_see()
        elif word == "speed":
            if rest not in (["pi"], ["full"]):
                raise Usage("emu speed pi, or emu speed full")
            c.ask("speed", pi=rest == ["pi"])
        elif word in ("use", "remove"):
            if len(rest) != 1:
                raise Usage(f"emu {word} <version>")
            print("firmware", c.ask(word, name=rest[0])["firmware"], "removed" if word == "remove" else "")
        else:
            session = Session(c)
            steps = split(rest) if word == "do" else [argv]
            if not steps:
                raise Usage("emu do <step>, <step>, ...")
            for step in steps:
                session.run(step)
            if word == "do" and not session.told:
                session.do_see()
    return 0


def main() -> int:
    if sys.stderr is None:      # the Windows app has no console: do not lose what went wrong
        paths.HOME.mkdir(parents=True, exist_ok=True)
        sys.stderr = open(paths.HOME / "window-errors.txt", "w", encoding="utf-8", buffering=1)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        return run(sys.argv[1:])
    except Usage as exc:
        print(exc, file=sys.stderr)
        return 2
    except client.EmulatorError as exc:
        print(exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
