"""The window: shuffy seen from the front, in its real proportions, and a small panel below.

Scroll over the dial to turn it. The mouse button on the dial is the knob's switch itself,
so clicks, double clicks and holds are timed by the firmware. Drawn only when something changes.
"""

import base64
import ctypes
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
for _name in ("SDL_VIDEO_X11_WMCLASS", "SDL_VIDEO_WAYLAND_WMCLASS"):
    os.environ.setdefault(_name, "shuffy-emulator")       # what a Linux desktop calls it in its lists
import pygame  # noqa: E402

from . import cli, client, paths  # noqa: E402

MM = 256 / 29.4                     # the picture is 29.4 mm wide: 2 points per pixel
CASE = pygame.Vector2(100, 60) * MM
MARGIN, PANEL = 22, 176
SIZE = (round(CASE.x) + 2 * MARGIN, round(CASE.y) + 2 * MARGIN + PANEL)
DEGREES = 360 / 24                  # the encoder has 24 detents
BACK, CASE_C, EDGE, KNOB_C = (236, 234, 228), (251, 250, 247), (205, 201, 190), (239, 106, 31)
INK, SOFT, LINE, WARN, GLASS = (36, 34, 30), (112, 107, 97), (207, 203, 192), (190, 50, 40), (12, 13, 15)
LIT, UNLIT = (225, 240, 255), (5, 7, 10)
NEWS = pygame.USEREVENT + 1


def at(x: float, y: float) -> pygame.Vector2:
    """A place in the case, in the millimetres of docs/DESIGN.md (y upwards), as a place in the window."""
    return pygame.Vector2(MARGIN + (x + 2.5) * MM, MARGIN + (57.5 - y) * MM)


KNOB, KNOB_R = at(80.5, 18.5), 13 * MM
SCREEN = pygame.Rect(at(3.3, 23.5), (256, 128))


def _icon() -> pygame.Surface:
    icon = pygame.Surface((64, 64), pygame.SRCALPHA)
    pygame.draw.rect(icon, CASE_C, (2, 12, 60, 40), border_radius=8)
    pygame.draw.rect(icon, GLASS, (7, 25, 25, 16), border_radius=2)
    pygame.draw.aacircle(icon, KNOB_C, (47, 34), 10)
    return icon


def _sleeper():
    """A function that sleeps until there is an event. pygame.event.wait() looks 1000 times a second instead."""
    folder = Path(pygame.__file__).parent
    for pattern in (".dylibs/libSDL2-2*.dylib", "SDL2.dll", "../pygame_ce.libs/libSDL2-2*.so*"):
        for file in folder.glob(pattern):
            try:
                wait = ctypes.CDLL(str(file)).SDL_WaitEvent
                wait.argtypes = [ctypes.c_void_p]
                return lambda: wait(None)
            except (OSError, AttributeError):
                pass
    return lambda: time.sleep(0.015)


class Commands:
    """Sends things to the device from a thread, in order, so that the window never waits."""

    def __init__(self, failed):
        self._waiting: list[tuple[str, dict]] = []
        self._ready = threading.Condition()
        self._failed = failed
        threading.Thread(target=self._run, daemon=True).start()

    def send(self, op: str, **more):
        with self._ready:
            last = self._waiting[-1] if self._waiting else None
            if op == "turn" and last and last[0] == "turn":
                last[1]["steps"] += more["steps"]
            else:
                self._waiting.append((op, more))
            self._ready.notify()

    def _run(self):
        try:
            with client.Client() as c:
                while True:
                    with self._ready:
                        self._ready.wait_for(lambda: self._waiting)
                        op, more = self._waiting.pop(0)
                    try:
                        c.ask(op, **more)
                    except client.EmulatorError as exc:
                        self._failed(str(exc))
        except (OSError, client.EmulatorError):
            pass


class Slow(Commands):
    """Loading firmware takes a moment. It must not hold up the knob."""


def choose_firmware() -> str | None:
    """The system's own dialog, in a program of its own. OSError: this system has none."""
    if sys.platform == "darwin":
        script = ('set b to button returned of (display dialog "Load firmware from" buttons {"Cancel", "Zip file", "Folder"} '
                  'default button "Folder" cancel button "Cancel" with title "shuffy emulator")\n'
                  'if b is "Folder" then\nPOSIX path of (choose folder with prompt "A shuffy software folder")\n'
                  'else\nPOSIX path of (choose file with prompt "A shuffy firmware zip" of type {"zip"})\nend if')
        command = ["osascript", "-e", script]
    elif paths.WINDOWS:
        script = ("Add-Type -AssemblyName System.Windows.Forms;[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
                  "$d=New-Object System.Windows.Forms.OpenFileDialog;$d.Title='A firmware zip, or shuffy.service in a software folder';"
                  "$d.Filter='Firmware|*.zip;shuffy.service';if($d.ShowDialog() -eq 'OK'){$d.FileName}")
        command = ["powershell", "-NoProfile", "-STA", "-Command", script]
    else:
        title = "A shuffy software folder"
        command = (["zenity", "--file-selection", "--directory", f"--title={title}"] if shutil.which("zenity") else
                   ["kdialog", "--title", title, "--getexistingdirectory", str(Path.home())])
    out = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                         **({"creationflags": subprocess.CREATE_NO_WINDOW} if paths.WINDOWS else {})).stdout.strip()
    if out.endswith("shuffy.service"):      # Windows has no dialog that takes a file or a folder
        return str(Path(out).parents[3])
    return out or None


class Window:
    def __init__(self):
        pygame.display.init()
        pygame.font.init()
        pygame.display.set_caption("shuffy emulator")
        if sys.platform != "darwin":        # a Mac takes the app's own
            pygame.display.set_icon(_icon())
        desktop = pygame.display.get_desktop_sizes()[0]
        fit = min(1.0, desktop[0] * 0.95 / SIZE[0], desktop[1] * 0.84 / SIZE[1])       # room for title and task bar
        # not pygame.SCALED: on Windows the picture turned black when the window changed size
        pygame.display.set_mode((round(SIZE[0] * fit), round(SIZE[1] * fit)), pygame.RESIZABLE)
        self.surface = pygame.Surface(SIZE, depth=32)       # everything is drawn here, then scaled to the window
        window = pygame.Window.from_display_module()
        window.minimum_size = (SIZE[0] // 3, SIZE[1] // 3)
        window.position = pygame.WINDOWPOS_CENTERED
        self.font = pygame.font.SysFont("helveticaneue,segoeui,dejavusans,arial", 15)
        self.small = pygame.font.SysFont("menlo,consolas,dejavusansmono,couriernew", 12)
        self.pixels = pygame.Surface((128, 64), depth=8)
        self.pixels.set_palette([UNLIT, LIT])
        self.angle = 0.0
        self.part = 0.0             # part of a detent that has been scrolled
        self.trackpad_until = 0.0
        self.pressed = False
        self.status: dict = {}
        self.versions: list[str] = []
        self.log: list[str] = []
        self.notice = ""
        self.lost = False
        self.first = 0              # first version shown in the list
        self.buttons: list[tuple[pygame.Rect, object]] = []
        self._news: list[dict] = []
        self._lock = threading.Lock()
        self._told = False
        self.commands = Commands(self._failed)
        self.slow = Slow(self._failed)
        self._watch = client.connect({"op": "watch"})
        if self._watch is None:
            raise client.EmulatorError("the emulator is not running")
        threading.Thread(target=self._listen, daemon=True).start()

    # -- news from other threads ---------------------------------------------------
    def _tell(self, news: dict):
        with self._lock:
            self._news.append(news)
            if self._told:
                return
            self._told = True
        pygame.event.post(pygame.event.Event(NEWS))

    def _failed(self, text: str):
        self._tell({"notice": text})

    def _listen(self):
        try:
            for line in self._watch.makefile("rb"):
                self._tell(json.loads(line))
        except (OSError, ValueError):
            pass
        self._tell({"lost": True})

    def _take_news(self):
        with self._lock:
            news, self._news, self._told = self._news, [], False
        for n in news:
            if "picture" in n:
                self._show(base64.b64decode(n["picture"]))
            self.log = (self.log + n.get("log", []))[-200:]
            if "status" in n:
                if n["status"]["firmware"] != self.status.get("firmware"):
                    self.notice = ""
                self.status, self.versions = n["status"], n["versions"]
            self.notice = n.get("notice", self.notice)
            self.lost = self.lost or "lost" in n

    def _show(self, picture: bytes):
        bits = bytes(b >> i & 1 for b in picture for i in range(7, -1, -1))
        view = self.pixels.get_buffer()
        pitch = self.pixels.get_pitch()
        for y in range(64):
            view.write(bits[y * 128:y * 128 + 128], y * pitch)

    # -- the dial ----------------------------------------------------------------------
    def turn(self, detents: float):
        self.part += detents
        whole = int(self.part + (1e-6 if self.part > 0 else -1e-6))      # thirds do not add up to exactly 1
        if whole:
            self.part -= whole
            self.angle = (self.angle + whole * DEGREES) % 360
            self.commands.send("turn", steps=whole)

    def scroll(self, amount: float):
        """A wheel sends whole notches: one detent each. A trackpad sends many small parts: three make a detent."""
        now = time.monotonic()
        if amount != int(amount):
            self.trackpad_until = now + 0.5
        self.turn(amount / 3 if now < self.trackpad_until else amount)

    def press(self, down: bool):
        if down != self.pressed:
            self.pressed = down
            self.commands.send("knob", pressed=down)

    # -- the canvas in the window ------------------------------------------------------------
    @staticmethod
    def shown() -> pygame.Rect:
        """The part of the window that the canvas fills."""
        whole = pygame.display.get_surface().get_rect()
        return pygame.Rect((0, 0), SIZE).fit(whole)

    def place(self, pos) -> pygame.Vector2:
        """A place in the window as a place on the canvas."""
        shown = self.shown()
        return (pygame.Vector2(pos) - shown.topleft) * (SIZE[0] / shown.width)

    # -- drawing ---------------------------------------------------------------------------
    def draw(self):
        s = self.surface
        s.fill(BACK)
        case = pygame.Rect((MARGIN, MARGIN), CASE)
        port = at(19.4, 57.5)
        pygame.draw.rect(s, EDGE, pygame.Rect(port.x - 6.5 * MM, port.y - 5, 13 * MM, 9), border_radius=4)
        pygame.draw.rect(s, CASE_C, case, border_radius=round(6 * MM))
        pygame.draw.rect(s, EDGE, case, 2, border_radius=round(6 * MM))
        pygame.draw.rect(s, GLASS, SCREEN.inflate(22, 22), border_radius=8)
        s.blit(pygame.transform.scale(self.pixels.convert(s), SCREEN.size), SCREEN)
        near = KNOB.distance_to(self.place(pygame.mouse.get_pos())) <= KNOB_R
        color = tuple(round(c * 0.86) for c in KNOB_C) if self.pressed else KNOB_C
        pygame.draw.aacircle(s, EDGE, KNOB, KNOB_R + (9 if near else 5))
        pygame.draw.aacircle(s, color, KNOB, KNOB_R - (3 if self.pressed else 0))
        pygame.draw.aacircle(s, CASE_C, KNOB + pygame.Vector2(0, -8.5 * MM).rotate(self.angle), 1.5 * MM)
        self._panel()
        window, shown = pygame.display.get_surface(), self.shown()
        window.fill(BACK)
        window.blit(s if shown.size == SIZE else pygame.transform.smoothscale(s, shown.size), shown)
        pygame.display.flip()

    def _text(self, text: str, x: int, y: int, color=INK, font=None, width: int = 0) -> pygame.Rect:
        font = font or self.font
        text = text.replace("\0", "")
        if width and font.size(text)[0] > width:
            while text and font.size(text + "…")[0] > width:
                text = text[:-1]
            text += "…"
        return self.surface.blit(font.render(text, True, color), (x, y))

    def _button(self, label: str, x: int, y: int, action) -> int:
        w = self.font.size(label)[0] + 24
        rect = pygame.Rect(x, y, w, 28)
        pygame.draw.rect(self.surface, CASE_C, rect, border_radius=8)
        pygame.draw.rect(self.surface, LINE, rect, 1, border_radius=8)
        self._text(label, x + 12, y + (28 - self.font.get_height()) // 2)
        self.buttons.append((rect, action))
        return x + w + 8

    def _panel(self):
        self.buttons = []
        x, y = MARGIN, SIZE[1] - PANEL - 6
        st = self.status
        state, battery = st.get("state", ""), st.get("battery", True)
        there = x
        if state == "off" and battery:
            there = self._button("Switch on", there, y, lambda: self.slow.send("on"))
        there = self._button("Pull battery out" if battery else "Put battery in", there, y,
                             lambda: self.commands.send("battery", there=not battery))
        there = self._button("Load firmware…", there, y, self._choose)
        there = self._button("Load again", there, y, self._again) if st.get("firmware") else there
        if st.get("choice"):
            player = st.get("player")
            there = self._button("Start Shuffy OS" if player else "Start old player", there, y,
                                 lambda: self.slow.send("boot", player=not player))
        if "pi_speed" in st:
            pi = st["pi_speed"]
            there = self._button("Full speed" if pi else "Pi speed" if st["pi_exact"] else "Pi speed (inexact)", there, y, lambda: self.slow.send("speed", pi=not pi))
        says = {"off": "Off. Hold the dial for 1 second to switch on" if battery else "Off, no battery",
                "starting": "Starting", "running": "On", "stopped": "On, but the firmware has ended",
                "halted": "Shut down. Let go of the dial"}.get(state, state)
        if st.get("starts", 0) > 1:
            says += f", started {st['starts']} times"
        if self.lost:
            says = "The emulator has stopped. Close this window and open it again"
        y += 40
        left = x + 290
        self._text(self.notice or says, left, y, WARN if self.notice or self.lost or state == "stopped" else INK, width=SIZE[0] - MARGIN - left)
        self.list_area = pygame.Rect(x, y, 270, PANEL - 48)
        self.first = max(0, min(self.first, len(self.versions) - 6))
        self._text("Firmware (or drop a folder or zip here)", x, y, SOFT, width=270)
        for i, name in enumerate(self.versions[self.first:self.first + 5]):
            row = pygame.Rect(x, y + 21 + i * 20, 270, 20)
            current = name == st.get("firmware")
            self._text(("● " if current else "○ ") + name, x, row.y, INK if current else SOFT, width=270)
            if not current:
                self.buttons.append((row, lambda name=name: self.slow.send("use", name=name)))
        for i, line in enumerate(self.log[-7:]):
            self._text(line, left, y + 22 + i * 15, WARN if "WARNING" in line or "Error" in line else SOFT, self.small, SIZE[0] - MARGIN - left)

    def _load(self, source: str):
        self.notice = "Loading…"
        self.slow.send("load", source=source)

    def _choose(self):
        def ask():
            try:
                source = choose_firmware()
            except OSError:
                return self._failed("Drop the folder or zip on this window instead")
            if source:
                self._tell({"notice": "Loading…"})
                self.slow.send("load", source=source)
        threading.Thread(target=ask, daemon=True).start()

    def _again(self):
        from . import firmware
        try:
            self._load(firmware.source(self.status["firmware"]))
        except (OSError, KeyError, ValueError):
            self.notice = "It is no longer known where this firmware came from"

    # -- main loop ---------------------------------------------------------------------------
    def handle(self, e) -> bool:
        """Returns whether the window has to be drawn again."""
        if e.type == NEWS:
            self._take_news()
        elif e.type == pygame.MOUSEWHEEL:
            place = self.place(pygame.mouse.get_pos())
            if KNOB.distance_to(place) <= KNOB_R:
                # down or right turns clockwise, and nothing but scrolling turns
                self.scroll(e.precise_x if abs(e.precise_x) > abs(e.precise_y) else -e.precise_y)
            elif self.list_area.collidepoint(place):
                self.first -= round(e.precise_y) or (1 if e.precise_y > 0 else -1)
            else:
                return False
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            if KNOB.distance_to(self.place(e.pos)) <= KNOB_R:
                self.press(True)
            else:
                for rect, action in self.buttons:
                    if rect.collidepoint(self.place(e.pos)):
                        self.notice = ""
                        action()
                        break
        elif (e.type == pygame.MOUSEBUTTONUP and e.button == 1) or e.type == pygame.WINDOWFOCUSLOST:
            self.press(False)
        elif e.type in (pygame.KEYDOWN, pygame.KEYUP):
            if e.key in (pygame.K_SPACE,):
                self.press(e.type == pygame.KEYDOWN)
        elif e.type == pygame.DROPFILE:
            self._load(e.file)
        elif e.type == pygame.MOUSEMOTION:
            near = KNOB.distance_to(self.place(e.pos)) <= KNOB_R
            changed, self._near = near != getattr(self, "_near", None), near
            return changed
        elif e.type not in (pygame.WINDOWEXPOSED, pygame.WINDOWSIZECHANGED, pygame.WINDOWLEAVE):
            return False
        return True

    def run(self):
        self.list_area = pygame.Rect(0, 0, 0, 0)
        self.draw()
        sleep = _sleeper()
        while True:
            sleep()
            events = pygame.event.get()
            if any(e.type == pygame.QUIT for e in events):
                return
            if any([self.handle(e) for e in events]):
                self.draw()


def main() -> int:
    c, started = cli.ready()
    with c:
        window = Window()
        if started:
            window.slow.send("on")
        try:
            window.run()
        finally:
            pygame.quit()
            if started:         # this window brought it to life
                c.ask("stop")
    return 0
