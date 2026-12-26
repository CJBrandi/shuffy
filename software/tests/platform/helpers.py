"""Test apps run as real processes against a real core. Only screen, controls and power-off are pretend."""

import contextlib
import os
import shutil
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

from shuffy.core.controls import Input
from shuffy.core.core import Core
from shuffy.core.runner import ProcessRunner
from shuffy.core.services import ServiceError
from shuffy.core.settings import Settings
from shuffy.manifest import load_manifest
from shuffy.sdk.screen import Screen
from shuffy.sim.pretend import pretend_services

# an app that speaks the protocol itself, without the library
RAW = """
import os, signal, socket, subprocess, sys, time
from shuffy.core.protocol import Decoder, encode_frame, encode_json
s = socket.socket(socket.AF_UNIX)
s.connect(os.environ["SHUFFY_SOCKET"])
decoder = Decoder()
def send(**m): s.sendall(encode_json(m))
def frame(b): s.sendall(encode_frame(bytes([b]) * 1024))
def messages():
    while data := s.recv(65536):
        yield from decoder.feed(data)
def say(*a): print(*a, flush=True)
"""
HELLO = RAW + "send(type='hello', api=1)\n"


class FakeControls:
    def __init__(self):
        self.waiting = []
        self.multi = False

    def push(self, name, value=1, times=1):
        self.waiting += [Input(name, value)] * times

    def filenos(self):
        return []

    def poll(self, now):
        out, self.waiting = self.waiting, []
        return out

    def next_wakeup(self, now):
        return None

    def held(self, now):
        return 0.0


class Clock:
    """Time that only passes when a test says so."""

    def __init__(self):
        self.now = 100.0
        self._runs_since = None

    def __call__(self):
        return self.now + (time.monotonic() - self._runs_since if self._runs_since else 0)

    def run(self):
        """From here on it is an ordinary clock. For the end of a test, where the core waits for its app."""
        self._runs_since = time.monotonic()


def write_app(folder: Path, code: str, name="Demo", app_id="test.demo"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "main.py").write_text(code)
    (folder / "shuffy.toml").write_text(
        f'id = "{app_id}"\nname = "{name}"\nversion = "1.0.0"\napi = 1\nrun = "main.py"\n')
    return load_manifest(folder)


class Rig:
    """A core with everything around it that a test wants to look at."""

    def __init__(self, tmp_path, *apps, show=None, controls=None, splash_s=0.0, **options):
        self.short = Path(tempfile.mkdtemp(prefix="shf", dir="/tmp"))   # Mac: socket paths have at most 104 bytes
        self.shown, self.offs, self.pids, self.closed = [], [], set(), False
        self.controls = controls or FakeControls()
        self.runner = ProcessRunner(data_root=tmp_path / "data")
        self.core = Core(show=show or self.shown.append, controls=self.controls, runner=self.runner,
                         apps=list(apps), socket_path=self.short / "app.sock",
                         poweroff=lambda: self.offs.append(True), splash_s=splash_s, **options)

    def until(self, condition, seconds=5.0):
        end = time.monotonic() + seconds
        while not condition():
            if time.monotonic() > end:
                raise AssertionError("timed out. App log:\n" + "\n".join(self.runner.log()))
            self.core.step(0.02)
            if self.runner.pid:
                self.pids.add(self.runner.pid)

    def run_for(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.core.step(0.02)

    def said(self, line):
        return lambda: line in self.runner.log()

    def close(self):
        if not self.closed:
            self.closed = True
            if isinstance(self.core.clock, Clock):
                self.core.clock.run()
            self.core.close()

    def finish(self):
        self.close()
        shutil.rmtree(self.short, ignore_errors=True)
        left = [p for p in self.pids if alive(p)]
        assert not left, f"app processes still running: {left}"


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


APPS = Path(__file__).resolve().parents[2] / "apps"


def on_screen(frame: bytes, text: str, invert=False) -> bool:
    """Is this text somewhere in the picture? Looks for its exact pixels, without the top line of the
    letters, which the tails of the row above (g, p, y) may reach into."""
    seen = Image.frombytes("1", (128, 64), frame)
    word = Screen()
    word.text(0, 0, text, invert=invert)
    w = min(128, word.text_width(text))
    part = word.image.crop((0, 1, w, 10))
    lit = part.tobytes()
    return any(seen.crop((x, y + 1, x + w, y + 10)).tobytes() == lit for y in range(55) for x in range(128 - w + 1))


class Person:
    """Somebody who uses one of shuffy's own apps, only by the knob and by looking."""

    def __init__(self, rig, tmp_path, app: str, *others, controls=None, more=(), broken=(), slow=(), **pretend):
        """broken: services whose state cannot be read, until mend(). slow: they answer after go.set()."""
        self.settings = Settings(tmp_path / "device")
        apps = [load_manifest(APPS / app), *others]
        self.waits = []         # put an Event here to make the next search or connection wait for it
        services = [*pretend_services(self.settings, lambda: apps, wait=self._wait, **pretend), *more]
        self.services = {s.name: s for s in services}
        self._whole = {name: self.services[name].state for name in broken}
        for name in broken:
            self.services[name].state = self._no_answer
        self.go = threading.Event()
        for name in slow:
            self.services[name].state = lambda state=self.services[name].state: (self.go.wait(10), state())[1]
        self.r = rig(*apps, services=services, own=lambda a: a.folder.parent == APPS, controls=controls)
        self.id = apps[0].id
        self.open()

    def _no_answer(self):
        raise ServiceError("No answer from inside")

    def breaks(self, name):
        """This service stops working while the app is open."""
        self._whole.setdefault(name, self.services[name].state)
        self.services[name].state = self._no_answer
        self.services[name].changed()

    def mend(self):
        for name, state in self._whole.items():
            self.services[name].state = state
            self.services[name].changed()

    def _wait(self, seconds):
        if self.waits:
            self.waits.pop(0).wait(10)

    def open(self):
        self.r.core.launch(self.id)
        self.r.until(lambda: self.r.core._greeted)
        self.r.run_for(0.15)

    def push(self, name, value=1):
        """Then wait until the screen has reacted and is still again. Some steps change nothing: not long."""
        before = self.r.shown[-1]
        self.r.controls.push(name, value)
        try:
            self.r.until(lambda: self.r.shown[-1] != before, 0.4)
        except AssertionError:
            return
        still = None
        while still != self.r.shown[-1]:
            still = self.r.shown[-1]
            self.r.run_for(0.06)

    def turn(self, steps):
        self.push("move", steps)

    def click(self):
        self.push("select")

    def back(self):
        self.push("back")

    def now(self, text, invert=False) -> bool:
        return on_screen(self.r.shown[-1], text, invert)

    def sees(self, *texts, chosen=None):
        for text in texts:
            self._until(lambda: self.now(text), f"{text!r} is not on the screen")
        if chosen:
            self._until(lambda: self.now(chosen, True), f"{chosen!r} is not chosen")

    def _until(self, condition, problem):
        try:
            self.r.until(condition, 3)
        except AssertionError as exc:
            picture = Image.frombytes("1", (128, 64), self.r.shown[-1])
            rows = "\n".join("".join(" #"[bool(picture.getpixel((x, y)))] for x in range(128)) for y in range(64))
            raise AssertionError(f"{problem}\n{rows}\n{exc}") from None

    def choose(self, text):
        """Turn down to this row and click it. Each step waits for the screen, however slow the computer is."""
        way, missed = 1, 0
        for _ in range(60):
            if self.now(text, True):
                return self.click()
            before = self.r.shown[-1]
            self.turn(way)
            missed = 0 if self.r.shown[-1] != before else missed + 1
            if missed == 2:         # the end of the list: perhaps a late picture made it go past the row
                way, missed = -way, 0
        self.sees(chosen=text)

    def past(self, *texts):
        """Wait until none of these is on the screen any more."""
        self._until(lambda: not any(self.now(t) or self.now(t, True) for t in texts), f"{texts} did not go")

    def type(self, text):
        """Type with the knob. Letters of the first page only, digits, and spaces."""
        groups = ["abc", "def", "ghi", "jkl", "mno", "pqrs", "tuv", "wxyz", "01234", "56789", " "]
        at = 0
        for c in text:
            group = next(i for i, g in enumerate(groups) if c in g)
            self.r.controls.push("move", group - at)
            if c != " ":            # a space has no second step
                self.r.controls.push("select")
                self.r.controls.push("move", groups[group].index(c))
            self.push("select")
            at = group
        self.r.controls.push("move", -1 - at)       # Done is one step to the left of the first group
        self.push("select")

    def state(self, service):
        return self.services[service].state()


class Web:
    """A web server on this computer. pages: path -> bytes, or a function that gets the request handler."""

    def __init__(self):
        self.pages, self.asked = {}, []
        web = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                web.asked.append((self.path, dict(self.headers)))
                page = web.pages.get(self.path)
                if callable(page):
                    with contextlib.suppress(OSError):
                        page(self)
                    return
                self.send_response(200 if page is not None else 404)
                self.send_header("Content-Length", str(len(page or b"")))
                self.end_headers()
                with contextlib.suppress(OSError):
                    self.wfile.write(page or b"")

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._http.server_port}"
        threading.Thread(target=self._http.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def close(self):
        self._http.shutdown()
        self._http.server_close()


def make_wheel(folder: Path, name: str, version="1.0", code="", requires=""):
    """A ready-built Python package with one module."""
    folder.mkdir(exist_ok=True)
    info = f"{name}-{version}.dist-info"
    with zipfile.ZipFile(folder / f"{name}-{version}-py3-none-any.whl", "w") as z:
        z.writestr(f"{name}.py", code or f"version = {version!r}\n")
        z.writestr(f"{info}/METADATA", f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
                   + (f"Requires-Dist: {requires}\n" if requires else ""))
        z.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        z.writestr(f"{info}/RECORD", "")
