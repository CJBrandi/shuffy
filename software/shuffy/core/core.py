"""The core: owns the screen and the controls, runs one app at a time, and switches shuffy off.

One thread, asleep in select() until a socket, a control or a deadline needs it. Nothing an
app does may stop it: an app is only ever talked to through a socket that never blocks, and
an app that breaks a rule is stopped.
"""

import logging
import os
import selectors
import socket
import struct
import sys
import time
from collections.abc import Callable
from pathlib import Path

from ..manifest import API, Manifest
from ..sdk.screen import Screen
from .controls import SYSTEM, Controls, Input
from .home import Home, message
from .protocol import Decoder, ProtocolError, encode_json

log = logging.getLogger("shuffy")

CLOSE_S = 2.0               # time an app has to end after "close"
HELLO_S = 10.0              # time an app has to connect and say hello
MAX_WAITING = 256 * 1024    # bytes an app may leave unread before it counts as frozen
LINE = 21                   # letters on one line of the screen


def peer_pid(connection: socket.socket) -> int:
    if sys.platform == "darwin":
        sol_local, local_peerpid = 0, 2         # from <sys/un.h>; Python has no names for them
        return struct.unpack("i", connection.getsockopt(sol_local, local_peerpid, 4))[0]
    return struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]


class Core:
    def __init__(self, *, show: Callable[[bytes], None], controls: Controls, runner, apps: list[Manifest],
                 socket_path: Path, poweroff: Callable[[], None], clock=time.monotonic):
        self._show_frame = show
        self.controls = controls
        self.runner = runner
        self.apps = apps
        self.poweroff = poweroff
        self.clock = clock
        self.hello_s = HELLO_S
        self.front: Manifest | None = None      # the app that has the screen and the controls
        self.off = False
        self._powering_off = False
        self._show_failing = False

        self._deadline: float | None = None     # when the app process must have said hello, or ended
        self._closing = False                   # an app without the screen is still ending
        self._next: Manifest | None = None      # starts as soon as that one has ended
        self._greeted = False
        self._connection: socket.socket | None = None
        self._decoder = Decoder()
        self._out = bytearray()
        self._move = 0                          # steps not sent yet, added up

        self._selector = selectors.DefaultSelector()
        self._wake_r, self._wake_w = os.pipe()
        os.set_blocking(self._wake_r, False)
        os.set_blocking(self._wake_w, False)
        self._socket_path = Path(socket_path)
        self._socket_path.unlink(missing_ok=True)
        self._listener = socket.socket(socket.AF_UNIX)
        self._listener.setblocking(False)
        self._listener.bind(str(self._socket_path))
        self._listener.listen()
        for source in (self._wake_r, self._listener, *controls.filenos()):
            self._selector.register(source, selectors.EVENT_READ)
        runner.on_exit = self.wake

        self.home = Home([a.name for a in apps])
        self._draw(self.home.draw())

    # -- main loop ---------------------------------------------------------------
    def run(self):
        while not self.off:
            self.step()

    def step(self, timeout: float | None = None):
        """Sleep until something happens (at most `timeout` seconds) and deal with it."""
        now = self.clock()
        due = [t - now for t in (self._deadline, self.controls.next_wakeup(now)) if t is not None]
        waits = due + ([timeout] if timeout is not None else [])
        for key, mask in self._selector.select(max(0.0, min(waits)) if waits else None):
            if key.fileobj == self._wake_r:
                os.read(self._wake_r, 4096)
            elif key.fileobj is self._listener:
                self._accept()
            elif key.fileobj is self._connection:
                if mask & selectors.EVENT_WRITE:
                    self._write()
                if mask & selectors.EVENT_READ and self._connection is not None:
                    self._read()
        front = self.front
        for event in self.controls.poll(self.clock()):
            # presses meant for an app that just went away must not start something at home
            if event.name in SYSTEM or self.front is front:
                self._input(event)
        self._check_app()

    def wake(self):
        """End a sleeping step(). May be called from another thread."""
        try:
            os.write(self._wake_w, b"x")
        except OSError:
            pass    # full: it is awake already. Closed: nobody is asleep

    def close(self):
        """Shut down without switching shuffy off. The app gets its moment to save."""
        self._powering_off = self.off = True    # no more inputs or starts, and no poweroff()
        self._next = None
        self._leave()
        try:
            while self._closing:
                self.step()
        finally:
            self._release()

    def _release(self):
        self._forget_app()
        for source in (self._listener, self._selector):
            source.close()
        os.close(self._wake_r)
        os.close(self._wake_w)
        self._socket_path.unlink(missing_ok=True)

    # -- apps --------------------------------------------------------------------
    def launch(self, app_id: str):
        """Start an app. One that still runs may end by itself first."""
        app = next(a for a in self.apps if a.id == app_id)
        if self._powering_off:
            return
        self._draw(message(f"{app.name}..."[:LINE]))
        if self.runner.running():
            self._leave()
            self._next = app
        else:
            self._start(app)

    def _start(self, app: Manifest):
        self._forget_app()
        self.front = app
        self._deadline = self.clock() + self.hello_s
        log.info("starting %s", app.id)
        try:
            self.runner.start(app, self._socket_path)
        except OSError as exc:
            log.warning("%s cannot be started: %s", app.id, exc)
            self._stop("stopped")

    def go_home(self, notice: str = ""):
        """Show the home list now. The app gets a moment to end by itself."""
        self._leave()
        self.home.notice = notice
        self._draw(self.home.draw())

    def _leave(self):
        if self.front is not None:
            self.front = None
            self._closing = True
            self._deadline = self.clock() + CLOSE_S
            if self._greeted:
                self._send({"type": "close"})

    def _stop(self, what: str):
        """The app in front broke down or broke a rule."""
        name = self.front.name if self.front else ""
        log.warning("%s %s", name, what)
        self._forget_app()
        if name:
            self.go_home(f"{name[:LINE - len(what) - 1]} {what}")

    def _forget_app(self):
        """No app after this: process gone, connection gone."""
        self._disconnect()
        self.runner.kill()
        self.front = None
        self._closing = self._greeted = False
        self._deadline = None

    def _check_app(self):
        late = self._deadline is not None and self.clock() >= self._deadline
        if self._closing:
            if late or not self.runner.running():
                self._forget_app()
        elif self.front is not None:
            if not self.runner.running():
                if self._greeted and self.runner.exit_code() == 0:
                    self._forget_app()
                    self.go_home()
                else:
                    self._stop("stopped")
            elif late:
                self._stop("stopped" if self._greeted else "did not start")
        if self._next is not None and not self._closing:
            app, self._next = self._next, None
            self._start(app)
        if self._powering_off and not self._closing and not self.off:
            self.off = True
            self.poweroff()

    # -- inputs ------------------------------------------------------------------
    def _input(self, event: Input):
        if self._powering_off:
            return
        if event.name == "power_off":
            log.info("powering off")
            self._powering_off = True
            self._next = None
            self._leave()
            self._draw(message("Powering off"))
        elif event.name == "home":
            if self.front is not None or self._next is not None:
                self._next = None
                self.go_home()
        elif self._next is not None:
            pass                    # nobody to give it to yet
        elif self.front is None:
            chosen = self.home.input(event)
            if chosen is None:
                self._draw(self.home.draw())
            else:
                self.launch(self.apps[chosen].id)
        elif self._greeted:
            if event.name == "move":
                self._move += event.value
                self._write()
            else:
                self._send({"type": "input", "name": event.name, "value": event.value})

    # -- the app's socket --------------------------------------------------------
    def _accept(self):
        try:
            connection, _ = self._listener.accept()
        except OSError:
            return
        try:
            welcome = self._connection is None and self.front is not None and self.runner.owns(peer_pid(connection))
        except OSError:
            welcome = False
        if not welcome:
            log.warning("connection refused: not from the app in front")
            connection.close()
            return
        connection.setblocking(False)
        self._connection, self._decoder = connection, Decoder()
        self._selector.register(connection, selectors.EVENT_READ)

    def _disconnect(self):
        if self._connection is not None:
            self._selector.unregister(self._connection)
            self._connection.close()
            self._connection = None
        self._out.clear()
        self._move = 0

    def _read(self):
        try:
            data = self._connection.recv(65536)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            # the end of the app, or nearly: _check_app looks at how it ended
            self._disconnect()
            if not self._closing:
                self._deadline = self.clock() + CLOSE_S
            return
        frame = None
        try:
            for item in self._decoder.feed(data):
                if isinstance(item, bytes) and self._greeted:
                    frame = item
                    self._send({"type": "frame_done"})
                else:
                    self._message(item)
                if self._connection is None:
                    return
        except ProtocolError as exc:
            log.warning("bad message: %s", exc)
            self._stop("stopped")
            return
        if frame is not None and self.front is not None:
            self._draw(frame)       # of several frames read at once only the last one matters

    def _message(self, item: dict | bytes):
        if not self._greeted:
            if isinstance(item, bytes) or item["type"] != "hello" or item.get("api") != API:
                raise ProtocolError(f"the first message must be hello with api {API}")
            self._greeted = True
            if not self._closing:
                self._deadline = None
            self._send({"type": "welcome", "width": Screen.WIDTH, "height": Screen.HEIGHT,
                        "permissions": list(self.front.permissions) if self.front else []})
            if self._closing:       # home was pressed before the app was ready
                self._send({"type": "close"})
        elif item["type"] == "quit":
            if self.front is not None:
                self.go_home()
        else:
            raise ProtocolError(f"unknown message {item['type']!r}")

    def _send(self, msg: dict):
        if self._connection is None:
            return
        self._pack_move()
        self._out += encode_json(msg)
        self._write()
        if len(self._out) > MAX_WAITING:
            self._stop("stopped")

    def _pack_move(self):
        if self._move:
            self._out += encode_json({"type": "input", "name": "move", "value": self._move})
            self._move = 0

    def _write(self):
        """Send what fits. Steps stay a number until there is room, so they add up instead of piling up."""
        if self._connection is None:
            return
        try:
            while self._out or self._move:
                if not self._out:
                    self._pack_move()
                del self._out[:self._connection.send(self._out)]
        except BlockingIOError:
            pass
        except OSError:
            self._out.clear()       # the app is gone; reading notices that
            self._move = 0
        events = selectors.EVENT_READ | (selectors.EVENT_WRITE if self._out else 0)
        self._selector.modify(self._connection, events)

    # -- screen ------------------------------------------------------------------
    def _draw(self, frame: bytes):
        try:
            self._show_frame(frame)
        except Exception as exc:
            if not self._show_failing:
                log.warning("the screen does not work, going on without it: %s", exc)
            self._show_failing = True
        else:
            self._show_failing = False
