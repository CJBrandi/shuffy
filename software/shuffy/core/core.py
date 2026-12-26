"""The core: owns the screen and the controls, runs one app at a time, and switches shuffy off.

One thread, asleep in select() until a socket, a control or a deadline needs it. Nothing an
app does may stop it: an app is only ever talked to through a socket that never blocks, and
an app that breaks a rule is stopped.
"""

import array
import logging
import os
import queue
import selectors
import socket
import struct
import sys
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from .. import config
from ..files import Files, FilesError
from ..manifest import API, Manifest
from ..sdk.screen import Screen
from .controls import HOME_S, SYSTEM, Controls, Input
from .menu import Menu, countdown, menu_order, message, splash
from .picker import Picker
from .protocol import Decoder, ProtocolError, encode_json
from .services import WRONG, Answer, Handle, Service, ServiceError, Services

log = logging.getLogger("shuffy")

CLOSE_S = 2.0               # time an app has to end after "close"
HELLO_S = 10.0              # time an app has to connect and say hello
MAX_WAITING = 256 * 1024    # bytes an app may leave unread before it counts as frozen
SPLASH_S = 1.5              # shortest time the splash is shown
MAX_OPEN = 8                # requests of an app that are not answered yet
LINE = 21                   # letters on one line of the screen


def peer_pid(connection: socket.socket) -> int:
    if sys.platform == "darwin":
        sol_local, local_peerpid = 0, 2         # from <sys/un.h>; Python has no names for them
        return struct.unpack("i", connection.getsockopt(sol_local, local_peerpid, 4))[0]
    return struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]


class Core:
    def __init__(self, *, show: Callable[[bytes], None], controls: Controls, runner, apps: list[Manifest],
                 socket_path: Path, poweroff: Callable[[], None], clock=time.monotonic,
                 boot: str | None = None, splash_s: float = SPLASH_S, services: Iterable[Service] = (),
                 own: Callable[[Manifest], bool] = lambda app: False):
        """`boot`: id of the app to open after the splash. Without it, or if it is not installed: the menu.
        `own`: is this one of shuffy's own apps, which may do more? An app's id or shuffy.toml proves nothing.
        """
        self._show_frame = show
        self.controls = controls
        self.runner = runner
        self.apps = menu_order(apps)
        self.poweroff = poweroff
        self.clock = clock
        self.hello_s = HELLO_S
        self.front: Manifest | None = None      # the app that has the screen and the controls
        self.off = False
        self._powering_off = False
        self._show_failing = False
        self._boot = boot
        self._splash_until: float | None = clock() + splash_s
        self._power_armed = False               # this hold began on the Power tile
        self._drawn = b""

        self._deadline: float | None = None     # when the app process must have said hello, or ended
        self._closing = False                   # an app without the screen is still ending
        self._next: Manifest | None = None      # starts as soon as that one has ended
        self._greeted = False
        self._connection: socket.socket | None = None
        self._connected = False                 # this app has had its connection; there is no second one
        self._decoder = Decoder()
        self._out = bytearray()
        self._files: list[list[int]] = []       # [place in _out, open file]: goes with the message that starts there
        self._move = 0                          # steps not sent yet, added up
        self._pick: tuple[int, Picker] | None = None    # the request and the file list that is on the screen
        self._multi = False                     # the app wants double and triple clicks
        self._open = 0                          # requests not answered yet
        self._watching: dict[str, str | None] = {}  # services whose changes the app wants to hear, and the error it knows of
        self._watches: set[int] = set()             # numbers of the requests that asked for that
        self._own = own
        self.last: Manifest | None = None       # the app that was started last
        self._ended: list[Callable[[], None]] = []      # to call when the running app has ended
        self._posted: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()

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
        self._services = Services(services, self.wake, wanted=lambda asked: asked[0] is self._connection)

        self.menu = Menu(self.apps)
        if splash_s > 0:
            self._draw(splash())
        else:
            self._end_splash()

    # -- main loop ---------------------------------------------------------------
    def run(self):
        while not self.off:
            self.step()

    def step(self, timeout: float | None = None):
        """Sleep until something happens (at most `timeout` seconds) and deal with it."""
        now = self.clock()
        due = [t - now for t in (self._deadline, self._splash_until, self.controls.next_wakeup(now)) if t is not None]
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
        while not self._posted.empty():
            self._call(self._posted.get())
        front = self.front
        for event in self.controls.poll(self.clock()):
            # presses meant for an app that just went away must not start something at home
            if event.name in SYSTEM or self.front is front:
                self._input(event)
        if not self.controls.held(self.clock()):
            self._power_armed = False
        self._pass_answers()
        self._check_app()
        if self._splash_until is not None and self.clock() >= self._splash_until:
            self._end_splash()
        self._show_menu()

    def wake(self):
        """End a sleeping step(). May be called from another thread."""
        try:
            os.write(self._wake_w, b"x")
        except OSError:
            pass    # full: it is awake already. Closed: nobody is asleep

    def post(self, fn: Callable[[], None]):
        """Have fn() called on the core's thread. May be called from another thread."""
        self._posted.put(fn)
        self.wake()

    def _call(self, fn: Callable[[], None]):
        try:
            fn()
        except Exception:
            log.exception("going on after a mistake")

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
        self._services.close(CLOSE_S)
        for source in (self._listener, self._selector):
            source.close()
        os.close(self._wake_r)
        os.close(self._wake_w)
        self._socket_path.unlink(missing_ok=True)

    @property
    def _in_menu(self) -> bool:
        """Is the menu what the user sees and works with?"""
        return self.front is None and self._next is None and self._splash_until is None and not self._powering_off

    def _end_splash(self):
        self._splash_until = None
        if self._powering_off:
            return
        if any(a.id == self._boot for a in self.apps):
            self.launch(self._boot, quiet=True)
        else:
            self._draw(self.menu.draw())

    # -- apps --------------------------------------------------------------------
    def replace(self, app_id: str, app: Manifest):
        """The app with this id has changed: show its new name and picture."""
        self.apps[next(i for i, a in enumerate(self.apps) if a.id == app_id)] = app
        chosen, notice = self.menu.chosen, self.menu.notice
        self.menu = Menu(self.apps)
        self.menu.chosen, self.menu.notice = chosen, notice
        self._show_menu()

    def set_apps(self, apps: list[Manifest], done: Callable[[], None] = lambda: None):
        """Apps were installed, updated or removed.

        If that is the app that runs, it is closed, and done() is called when it has ended.
        Otherwise done() is called right away.
        """
        new = {a.id: a for a in apps}

        def changed(app: Manifest) -> str:
            """What happened to it, or nothing."""
            if app.id not in new:
                return "removed"
            return "updated" if new[app.id].folder != app.folder else ""

        def notice(app: Manifest, what: str) -> str:
            return f"{app.name[:LINE - len(what) - 5]} was {what}"

        place, on_power, chosen = self.menu.chosen, self.menu.on_power, None if self.menu.on_power else (
            self.apps[self.menu.chosen].id)
        said = self.menu.notice
        self.apps = menu_order(apps)
        self.menu = Menu(self.apps)
        ids = [a.id for a in self.apps]
        self.menu.notice = said
        self.menu.chosen = len(ids) if on_power else (
            ids.index(chosen) if chosen in ids else min(place, max(0, len(ids) - 1)))

        if self.last is not None and (self.front or self._closing) and changed(self.last):
            self._ended.append(done)
        else:
            self._call(done)
        if self.front is not None and (what := changed(self.front)):
            self.go_home(notice(self.front, what))
        elif self._next is not None and (what := changed(self._next)):
            if what == "removed":
                self.menu.notice, self._next = notice(self._next, what), None
            else:
                self._next = new[self._next.id]
        self._show_menu()

    def launch(self, app_id: str, quiet: bool = False):
        """Start an app. One that still runs may end by itself first.

        `quiet`: leave the screen as it is until the app draws.
        """
        app = next(a for a in self.apps if a.id == app_id)
        if self._powering_off:
            return
        self._splash_until = None
        self._power_armed = False
        if not quiet:
            self._draw(message(f"{app.name}..."[:LINE]))
        if self.runner.running():
            self._leave()
            self._next = app
        else:
            self._start(app)

    def _start(self, app: Manifest):
        self._forget_app()
        self.front = self.last = app
        self._deadline = self.clock() + self.hello_s
        log.info("starting %s", app.id)
        try:
            self.runner.start(app, self._socket_path)
        except OSError as exc:
            log.warning("%s cannot be started: %s", app.id, exc)
            self._stop("stopped")

    def go_home(self, notice: str = ""):
        """Show the menu now. The app gets a moment to end by itself."""
        self._leave()
        self.menu.notice = notice
        self._draw(self.menu.draw())

    def _leave(self):
        self.controls.multi = False
        self._pick = None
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
        self.controls.multi = False
        self._pick = None
        self._closing = self._greeted = self._connected = False
        self._deadline = None
        ended, self._ended = self._ended, []
        for fn in ended:
            self._call(fn)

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
            self._services.close(CLOSE_S)      # above all, the music stops before the power goes
            self.poweroff()

    # -- inputs ------------------------------------------------------------------
    def _input(self, event: Input):
        if self._powering_off:
            return
        if event.name == "back":
            self._power_armed = self._in_menu and self.menu.on_power
        if event.name == "power_off" or (event.name == "home" and self._power_armed):
            log.info("powering off")
            self._powering_off = True
            self._next = None
            self._leave()
            self._draw(message("Powering off"))
        elif self._splash_until is not None:
            pass
        elif event.name == "home" or (event.name == "back" and self._next is not None):
            if self.front is not None or self._next is not None:
                self._next = None
                self.go_home()
        elif self._next is not None:
            pass                    # nobody to give it to yet
        elif self.front is None:
            chosen = self.menu.input(event)
            if chosen is not None:
                self.launch(chosen)
        elif self._pick is not None:
            self._pick_input(event)
        elif event.name == "back" and not self._greeted:
            self.go_home()
        elif self._greeted:
            if event.name == "move":
                self._move += event.value
                self._write()
            else:
                self._send({"type": "input", "name": event.name, "value": event.value})

    def _show_menu(self):
        """Draw the menu if it looks different now. A hold adds the bar under Power, then the countdown."""
        if not self._in_menu:
            return
        held = self.controls.held(self.clock())
        if held >= HOME_S:
            frame = countdown(held)
        else:
            frame = self.menu.draw(held if self._power_armed else 0.0)
        if frame != self._drawn:
            self._draw(frame)

    # -- the app's socket --------------------------------------------------------
    def _accept(self):
        try:
            connection, _ = self._listener.accept()
        except OSError:
            return
        try:
            welcome = not self._connected and self.front is not None and self.runner.owns(peer_pid(connection))
        except OSError:
            welcome = False
        if not welcome:
            log.warning("connection refused: not from the app in front")
            connection.close()
            return
        connection.setblocking(False)
        self._connected = True
        self._connection, self._decoder = connection, Decoder()
        self._selector.register(connection, selectors.EVENT_READ)

    def _disconnect(self):
        if self._connection is not None:
            self._selector.unregister(self._connection)
            self._connection.close()
            self._connection = None
        self._out.clear()
        for _, fd in self._files:
            os.close(fd)
        self._files = []
        self._move = self._open = 0
        self._pick = None
        self._watching, self._watches = {}, set()
        self._services.app_gone()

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
        if frame is not None and self.front is not None and self._pick is None:
            self._draw(frame)       # of several frames read at once only the last one matters

    def _message(self, item: dict | bytes):
        if not self._greeted:
            if isinstance(item, bytes) or item["type"] != "hello" or item.get("api") != API:
                raise ProtocolError(f"the first message must be hello with api {API}")
            self._set_multi(item.get("multi", False))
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
        elif item["type"] == "clicks":
            self._set_multi(item.get("multi"))
        elif item["type"] == "request":
            self._request(item)
        else:
            raise ProtocolError(f"unknown message {item['type']!r}")

    def _set_multi(self, multi):
        if not isinstance(multi, bool):
            raise ProtocolError("multi must be true or false")
        self._multi = multi
        self.controls.multi = multi and self.front is not None and self._pick is None

    def _request(self, item: dict):
        number, do, args = item.get("id"), item.get("do"), item.get("args", {})
        if type(number) is not int or not isinstance(do, str) or not isinstance(args, dict):
            raise ProtocolError("a request needs a whole number as id, a text as do, and an object as args")
        app = self.front
        if app is None:
            return      # it is ending
        full = self._open + len(self._files) >= MAX_OPEN     # also files the app has not taken yet
        if do == "files.pick" and not full:
            self._pick_file(number, args)
            return
        try:
            if full:
                raise ServiceError("shuffy is busy")
            self._services.request((self._connection, number), do, args, app.permissions, self._own(app))
        except ServiceError as exc:
            self._send({"type": "reply", "id": number, "ok": False, "error": str(exc)})
            return
        self._open += 1
        if do.endswith(".watch"):
            self._watching.setdefault(do.removesuffix(".watch"))
            self._watches.add(number)

    # -- app.pick_file ------------------------------------------------------------
    def _shared(self) -> Files:
        root = Path(self.runner.files)
        return Files(root, music=Path(config.MUSIC_DIR) if root == Path(config.SHARED_DIR) else None)

    def _pick_file(self, number: int, args: dict):
        suffix = args.get("suffix", "")
        if self._pick is not None or not isinstance(suffix, str):
            self._send({"type": "reply", "id": number, "ok": False,
                        "error": "shuffy is busy" if self._pick else "shuffy cannot do that"})
            return
        self._pick = number, Picker(self._shared(), suffix)
        self.controls.multi = False
        self._draw(self._pick[1].draw())

    def _pick_input(self, event: Input):
        number, picker = self._pick
        if event.name == "move":
            picker.move(event.value)
            done = False
        elif event.name in ("select", "double", "triple"):
            done = picker.select()
        elif event.name == "back":
            done = picker.back()
        else:
            return
        if not done:
            self._draw(picker.draw())
            return
        self._pick = None
        self.controls.multi = self._multi
        head = {"type": "reply", "id": number, "ok": True}
        if picker.chosen is None:
            self._send({**head, "result": {"name": None}})
            return
        try:
            with self._shared().open(picker.chosen) as f:
                fd = os.dup(f.fileno())
        except (FilesError, OSError) as exc:
            error = str(exc) if isinstance(exc, FilesError) else WRONG
            self._send({"type": "reply", "id": number, "ok": False, "error": error})
            return
        self._send_file({**head, "result": {"name": picker.chosen.rsplit("/", 1)[-1]}, "file": True}, fd)

    def _pass_answers(self):
        for answer in self._services.answers():
            if answer.asked is None:
                self._pass_news(answer)
                continue
            connection, number = answer.asked
            fd, value = None, answer.value
            if isinstance(value, Handle):
                value, fd = value.value, value.fd
            if connection is not self._connection:
                if fd is not None:
                    os.close(fd)
                continue        # that app is gone
            self._open -= 1
            if number in self._watches:
                self._watches.discard(number)
                self._watching[answer.service] = None if answer.ok else str(answer.value)
            head = {"type": "reply", "id": number, "ok": answer.ok}
            if fd is not None:
                self._send_file({**head, "result": value, "file": True}, fd)
                continue
            self._send_result({**head, "result" if answer.ok else "error": value},
                              {**head, "ok": False, "error": WRONG})

    def _send_file(self, message: dict, fd: int):
        """A reply with an open file beside it."""
        if not hasattr(socket, "SCM_RIGHTS"):       # the emulator on Windows
            os.close(fd)
            self._send({"type": "reply", "id": message["id"], "ok": False, "error": "Windows cannot do that"})
            return
        self._pack_move()
        self._files.append([len(self._out), fd])
        self._send(message)

    def _pass_news(self, answer: Answer):
        """A new state of a service, or once that there is none any more."""
        if answer.service not in self._watching:
            return
        error = None if answer.ok else str(answer.value)
        if error is None:
            self._send_result({"type": "event", "name": answer.service, "value": answer.value}, None)
        elif error != self._watching[answer.service]:
            self._send_result({"type": "event", "name": answer.service, "error": error}, None)
        self._watching[answer.service] = error

    def _send_result(self, message: dict, instead: dict | None):
        """A service may have answered with something that is no JSON or too long."""
        try:
            encode_json(message)
        except (ValueError, TypeError, RecursionError) as exc:
            log.warning("an answer cannot be sent: %s", type(exc).__name__)
            message = instead
        if message:
            self._send(message)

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
                self._send_part()
        except BlockingIOError:
            pass
        except OSError:
            self._out.clear()       # the app is gone; reading notices that
            for _, fd in self._files:
                os.close(fd)
            self._files = []
            self._move = 0
        events = selectors.EVENT_READ | (selectors.EVENT_WRITE if self._out else 0)
        self._selector.modify(self._connection, events)

    def _send_part(self):
        """A file goes with the first byte of its message."""
        if self._files and self._files[0][0] == 0:
            fd = self._files[0][1]
            end = self._files[1][0] if len(self._files) > 1 else len(self._out)
            sent = self._connection.sendmsg([self._out[:end]], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [fd]))])
            self._files.pop(0)
            os.close(fd)
        else:
            sent = self._connection.send(self._out[:self._files[0][0]] if self._files else self._out)
        del self._out[:sent]
        for entry in self._files:
            entry[0] -= sent

    # -- screen ------------------------------------------------------------------
    def _draw(self, frame: bytes):
        self._drawn = frame
        try:
            self._show_frame(frame)
        except Exception as exc:
            if not self._show_failing:
                log.warning("the screen does not work, going on without it: %s", exc)
            self._show_failing = True
        else:
            self._show_failing = False
