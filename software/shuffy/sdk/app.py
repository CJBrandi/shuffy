"""App: what every shuffy app starts from. How to use it: docs/apps/README.md

Every function of yours runs on the main thread, one after the other. Drawing happens
after them, and only when the last picture has reached the screen, so an app can never
be more than one picture ahead.
"""

import array
import collections
import contextlib
import functools
import os
import queue
import selectors
import socket
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from ..core.protocol import Decoder, encode_frame, encode_json
from ..files import Files, FilesError
from ..manifest import API
from .data import Data
from .screen import Screen
from .services import Music, Volume, Wifi
from .sound import Sound
from .ui import MOVE_S, Ui

NOT_STARTED = "Start this app with: shuffy sim <folder>"
MAX_OPEN = 8            # requests sent and not answered; the core refuses more
LONGEST_STEP = 0.25     # seconds: after a pause a game goes on instead of jumping


class _Gone(Exception):
    """The core has closed the connection."""


class _NoFiles:
    def _refuse(self, *args, **more):
        raise FilesError("This app needs the permission files")

    list = open = free = _refuse


class App:
    def __init__(self):
        self.screen = Screen()
        self.ui = Ui()
        self.permissions: tuple[str, ...] = ()      # known once run() has started
        self._inputs: dict[str, Callable[[int], None]] = {}
        self._tick: Callable[[float], None] | None = None
        self._tick_s = 0.0
        self._draw: Callable[[Screen], None] | None = None
        self._on_close: Callable[[], None] | None = None

        self.music = Music(self.request)
        self.volume = Volume(self.request)
        self.wifi = Wifi(self.request)
        self.sound = Sound(self.request, self.ui.message)
        self._files_came: collections.deque[int] = collections.deque()     # open files, for the replies that say so

        self._number = 0
        self._asked: dict[int, tuple] = {}              # number -> (done, failed)
        self._to_ask: collections.deque[dict] = collections.deque()
        self._watchers: dict[str, list[tuple]] = {}     # service -> [(changed, failed)]
        self._multi = False         # what shuffy was told last
        self._ended = False
        self._quit = False
        self._welcomed = False
        self._dirty = True          # there is something new to draw
        self._can_send = True       # the last frame has been shown
        self._decoder = Decoder()
        self._results: queue.SimpleQueue = queue.SimpleQueue()
        self._wake_r, self._wake_w = os.pipe()
        os.set_blocking(self._wake_r, False)
        os.set_blocking(self._wake_w, False)

    # -- what an app says it wants -------------------------------------------------
    def on_move(self, fn: Callable[[int], None]):
        """fn(steps): next is +1, previous is -1. Quick steps arrive added up."""
        self._inputs["move"] = fn
        return fn

    def on_select(self, fn: Callable[[], None]):
        """fn()"""
        self._inputs["select"] = lambda value: fn()
        return fn

    def on_double(self, fn: Callable[[], None]):
        """fn(), for a double click. Makes every click of this app wait 0.3 s, to see if another one follows."""
        self._inputs["double"] = lambda value: fn()
        return fn

    def on_triple(self, fn: Callable[[], None]):
        """fn(), for a triple click. Makes clicks wait, like on_double."""
        self._inputs["triple"] = lambda value: fn()
        return fn

    def on_back(self, fn: Callable[[], bool | None]):
        """fn(), when the knob is held. Return True to stay in the app. Otherwise it ends."""
        self._inputs["back"] = lambda value: fn()
        return fn

    def on(self, name: str):
        """fn(value), for any other input"""
        def keep(fn: Callable[[int], None]):
            self._inputs[name] = fn
            return fn
        return keep

    def on_tick(self, fps: float = 30):
        """fn(dt), fps times a second. dt is the time since the last call, in seconds."""
        def keep(fn: Callable[[float], None]):
            self._tick, self._tick_s = fn, 1 / fps
            return fn
        return keep

    def on_draw(self, fn: Callable[[Screen], None]):
        """fn(screen), on an empty screen, whenever something may have changed"""
        self._draw = fn
        return fn

    def on_close(self, fn: Callable[[], None]):
        """fn(), once, when the app ends. There are 2 seconds before it is stopped."""
        self._on_close = fn
        return fn

    # -- what an app can do ----------------------------------------------------------
    @functools.cached_property
    def data(self) -> Data:
        folder = os.environ.get("SHUFFY_DATA")
        if not folder:
            sys.exit(NOT_STARTED)
        return Data(Path(folder))

    @functools.cached_property
    def files(self) -> Files:
        """The shared folder. Needs the permission files, and files-write for writing."""
        folder = os.environ.get("SHUFFY_FILES")
        if not folder:
            return _NoFiles()
        return Files(Path(folder), music=os.environ.get("SHUFFY_MUSIC"), write=bool(os.environ.get("SHUFFY_FILES_WRITE")))

    def pick_file(self, suffix: str = "", done: Callable[[object], None] | None = None,
                  failed: Callable[[str], None] | None = None):
        """shuffy shows the files of the shared folder that end in `suffix`. done(file) gets the chosen
        one, open for reading as bytes, or None if the user went back. Needs no permission."""
        def came(result: dict):
            if done:
                done(open(result["fd"], "rb") if "fd" in result else None)
            elif "fd" in result:
                os.close(result["fd"])
        self.request("files.pick", {"suffix": suffix}, came, failed)

    def redraw(self):
        """Draw again. Only needed after a change that no input, tick or result caused."""
        self._dirty = True

    def quit(self):
        """End the app and go home."""
        self._ended = self._quit = True

    def background(self, fn: Callable[[], object], done: Callable[[object], None] | None = None):
        """Run slow work beside the app: fn() in a thread, then done(result) on the main thread."""
        def work():
            try:
                self._results.put((done, fn(), None))
            except BaseException as exc:
                self._results.put((None, None, exc))
            try:
                os.write(self._wake_w, b"x")
            except OSError:
                pass        # full: awake already
        threading.Thread(target=work, daemon=True).start()

    def request(self, do: str, args: dict | None = None, done: Callable[[object], None] | None = None,
                failed: Callable[[str], None] | None = None):
        """Ask shuffy to do something, like "wifi.scan". done(result) or failed(text) follows later."""
        self._number += 1
        self._asked[self._number] = (done, failed or self.ui.message)
        self._to_ask.append({"type": "request", "id": self._number, "do": do, "args": args or {}})

    def ask(self, text: str, do: str, args: dict | None = None, done: Callable[[object], None] | None = None,
            left: Callable[[], None] | None = None, failed: Callable[[str], None] | None = None):
        """Like request, with `text` on the screen until the answer comes. If the user goes back, left()
        is called and done() never is. The same after they have read why it did not work, unless you
        give failed(error)."""
        busy = self.ui.busy(text, left)

        def answered(result):
            if busy.close() and done:
                done(result)

        def refused(error: str):
            if busy.close():
                failed(error) if failed else self.ui.message(error, left)

        self.request(do, args, answered, refused)

    def watch(self, service: str, changed: Callable[[dict], None], failed: Callable[[str], None] | None = None):
        """changed(state) is called soon, and again whenever something about this service changes.
        failed(error): it does not work now, or has stopped working. changed() follows once it works again.
        Without failed, only the first answer is shown if it is an error."""
        self._watchers.setdefault(service, []).append((changed, failed))
        self.request(f"{service}.watch", done=changed, failed=failed)

    def run(self):
        """Start. Returns when the app has ended."""
        path = os.environ.get("SHUFFY_SOCKET")
        if not path:
            sys.exit(NOT_STARTED)
        with socket.socket(socket.AF_UNIX) as self._socket, selectors.DefaultSelector() as selector:
            gone = False
            try:
                self._connect(path)
                selector.register(self._socket, selectors.EVENT_READ)
                selector.register(self._wake_r, selectors.EVENT_READ)
                self._loop(selector)
            except _Gone:
                gone = True
            if self._on_close and self._welcomed:
                self._on_close()
            if gone:
                sys.exit("shuffy is gone")
            if self._quit:
                with contextlib.suppress(OSError):      # home was pressed at the same moment
                    self._socket.sendall(encode_json({"type": "quit"}))

    # -- inside ------------------------------------------------------------------------
    def _connect(self, path: str):
        try:
            self._socket.connect(path)
            self._multi = self._wants_multi()
            self._socket.sendall(encode_json({"type": "hello", "api": API, "multi": self._multi}))
        except OSError as exc:
            raise _Gone from exc

    def _loop(self, selector):
        waiting = self._receive(wait=True)
        self._welcomed = True
        self.permissions = tuple(waiting.pop(0)["permissions"])     # the first message is always the welcome
        last = next_tick = moved = time.monotonic()
        while True:
            for message in waiting:
                self._handle(message)
                if self._ended:
                    return
            self._take_results()
            now = time.monotonic()
            if self._tick and now >= next_tick and not self._ended:
                self._tick(min(now - last, LONGEST_STEP))
                last, next_tick = now, max(next_tick + self._tick_s, now)
                self._dirty = True
            if self._ended:
                return
            self._tell_clicks()
            self._ask()
            if self.ui.moving and now >= moved + MOVE_S:
                moved, self._dirty = now, True
            self._show()
            pause = max(0.0, next_tick - time.monotonic()) if self._tick else None
            if self.ui.moving:
                pause = MOVE_S if pause is None else min(pause, MOVE_S)
            for key, _ in selector.select(pause):
                if key.fileobj == self._wake_r:
                    os.read(self._wake_r, 4096)
            waiting = self._receive()

    def _receive(self, wait: bool = False) -> list[dict]:
        """All messages that are here, with steps that follow each other added up."""
        messages: list[dict] = []
        while not (wait and messages):
            try:
                data, extra, _, _ = self._socket.recvmsg(65536, socket.CMSG_SPACE(8 * 4), 0 if wait else socket.MSG_DONTWAIT)
            except BlockingIOError:
                break
            except OSError as exc:
                raise _Gone from exc
            for level, kind, content in extra:
                if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                    for fd in array.array("i", content[:len(content) // 4 * 4]):
                        os.set_inheritable(fd, False)
                        self._files_came.append(fd)
            if not data:
                raise _Gone
            messages += self._decoder.feed(data)
        out: list[dict] = []
        for m in messages:
            if m.get("name") == "move" and out and out[-1].get("name") == "move":
                out[-1]["value"] += m["value"]
            elif m["type"] == "frame_done":     # not in the way of adding up
                self._can_send = True
            else:
                out.append(m)
        return out

    def _handle(self, message: dict):
        if message["type"] == "close":
            self._ended = True
        elif message["type"] == "reply":
            done, failed = self._asked.pop(message["id"])
            if message["ok"]:
                result = message["result"]
                if message.get("file"):
                    fd = self._files_came.popleft()
                    if done:
                        result = {**result, "fd": fd}
                    else:
                        os.close(fd)
                if done:
                    done(result)
            else:
                failed(message["error"])
            self._dirty = True
        elif message["type"] == "event":
            for changed, failed in self._watchers.get(message["name"], ()):
                if "error" not in message:
                    changed(message["value"])
                elif failed:
                    failed(message["error"])
            self._dirty = True
        elif message["type"] == "input":
            name, value = message["name"], message["value"]
            clicks = {"double": 2, "triple": 3}.get(name, 0)
            if clicks and not self.ui.open and name not in self._inputs:
                for _ in range(clicks):         # nobody handles it as one, so it is that many clicks
                    if not self._ended:
                        self._input("select", 1)
            else:
                self._input(name, value)
            self._dirty = True

    def _input(self, name: str, value: int):
        if self.ui.input(name, value):
            return
        handler = self._inputs.get(name)
        stay = handler(value) if handler else None
        if name == "back" and stay is not True:
            self.quit()

    def _wants_multi(self) -> bool:
        """Waiting to see if a click becomes a double click is only worth it where one means something."""
        return ("double" in self._inputs or "triple" in self._inputs) and not self.ui.open

    def _tell_clicks(self):
        if self._multi != self._wants_multi():
            self._multi = not self._multi
            try:
                self._socket.sendall(encode_json({"type": "clicks", "multi": self._multi}))
            except OSError as exc:
                raise _Gone from exc

    def _ask(self):
        while self._to_ask and len(self._asked) - len(self._to_ask) < MAX_OPEN:
            try:
                self._socket.sendall(encode_json(self._to_ask.popleft()))
            except OSError as exc:
                raise _Gone from exc

    def _take_results(self):
        while not self._ended:
            try:
                done, result, error = self._results.get_nowait()
            except queue.Empty:
                return
            if error is not None:
                raise error
            if done:
                done(result)
            self._dirty = True

    def _show(self):
        if self._dirty and self._can_send and (self._draw or self.ui.open):
            self._dirty = False         # first, so that redraw() inside the drawing counts
            self.screen.clear()
            if not self.ui.draw(self.screen):
                self._draw(self.screen)
            self._can_send = False
            frame = encode_frame(self.screen.frame())
            try:
                self._socket.sendall(frame)
            except OSError as exc:
                raise _Gone from exc
