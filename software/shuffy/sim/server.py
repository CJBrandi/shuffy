"""The simulator's web page. Only this computer can open it."""

import base64
import json
import re
import threading
from collections import deque
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..core.controls import Input

PORTS_TO_TRY = 21
LOG_LINES = 500
MAX_BODY = 1000
PAGE = Path(__file__).with_name("page.html")


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False


class SimServer:
    def __init__(self, push: Callable[[Input], None], port: int = 8128, *, knob: Callable[[str, int | bool], None]):
        self.push = push
        self.knob = knob
        self._pages = 0
        self._changed = threading.Condition()
        self._frame = bytes(1024)
        self._frame_number = 0
        self._log: deque[str] = deque(maxlen=LOG_LINES)
        self._logged = 0
        self._stopped = False
        handler = type("Handler", (_Handler,), {"sim": self})
        for candidate in range(port, port + PORTS_TO_TRY):
            try:
                self._http = _Server(("127.0.0.1", candidate), handler)
                break
            except OSError:
                if candidate == port + PORTS_TO_TRY - 1:
                    raise

    @property
    def address(self):
        return self._http.server_address

    @property
    def port(self) -> int:
        return self._http.server_port

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def start(self):
        threading.Thread(target=self._http.serve_forever, daemon=True).start()

    def stop(self):
        with self._changed:
            self._stopped = True
            self._changed.notify_all()
        threading.Thread(target=self._http.shutdown, daemon=True).start()   # waits for ever if start() never ran
        self._http.server_close()

    def show(self, frame: bytes):
        with self._changed:
            self._frame = frame
            self._frame_number += 1
            self._changed.notify_all()

    def log(self, line: str):
        with self._changed:
            self._log.append(line)
            self._logged += 1
            self._changed.notify_all()

    def events(self):
        """For one open page: the current picture and log, then every change. A slow page skips pictures."""
        with self._changed:
            self._pages += 1
        try:
            yield from self._news()
        finally:
            with self._changed:
                self._pages -= 1
                last = self._pages == 0
            if last:
                self.knob("pressed", False)     # nobody is left who could let go of it

    def _news(self):
        frame_number, logged = -1, 0
        while True:
            with self._changed:
                news = self._changed.wait_for(
                    lambda: self._stopped or frame_number != self._frame_number or logged != self._logged, timeout=1)
                if self._stopped:
                    return
                frame = self._frame if frame_number != self._frame_number else None
                missed = min(self._logged - logged, len(self._log))
                lines = list(self._log)[len(self._log) - missed:]
                frame_number, logged = self._frame_number, self._logged
            if not news:
                yield ": still here\n\n"        # finds out when the page has been closed
            if frame is not None:
                yield f"event: frame\ndata: {json.dumps(base64.b64encode(frame).decode())}\n\n"
            for line in lines:
                yield f"event: log\ndata: {json.dumps(line)}\n\n"


def parse_input(body: bytes) -> Input | None:
    try:
        data = json.loads(body)
        name, value = data["name"], data.get("value", 1)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None
    if not isinstance(name, str) or not re.fullmatch(r"[a-z_]{1,20}", name):
        return None
    if type(value) is not int or not -100 <= value <= 100:
        return None
    return Input(name, value)


def parse_knob(body: bytes) -> tuple[str, int | bool] | None:
    try:
        (what, value), = json.loads(body).items()
    except (ValueError, TypeError, AttributeError, RecursionError):
        return None
    if what == "pressed" and type(value) is bool:
        return what, value
    if what == "steps" and type(value) is int and -100 <= value <= 100:
        return what, value
    return None


class _Handler(BaseHTTPRequestHandler):
    sim: SimServer

    def log_message(self, *args):
        pass

    def _allowed(self) -> bool:
        """Other web sites must not be able to press buttons here."""
        ours = {f"127.0.0.1:{self.sim.port}", f"localhost:{self.sim.port}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") in ours and (origin is None or origin in {f"http://{o}" for o in ours}):
            return True
        self._answer(403)
        return False

    def _answer(self, status: int, body: bytes = b"", kind: str = "text/plain"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._allowed():
            return
        if self.path == "/":
            self._answer(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            events = self.sim.events()
            try:
                for event in events:
                    self.wfile.write(event.encode("utf-8", "replace"))
            except OSError:
                pass        # the page was closed
            finally:
                events.close()
        else:
            self._answer(404)

    def do_POST(self):
        if not self._allowed():
            return
        if self.path not in ("/input", "/knob"):
            return self._answer(404)
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal() or int(length) > MAX_BODY:
            self.close_connection = True
            return self._answer(400)
        body = self.rfile.read(int(length))
        if self.path == "/knob":
            change = parse_knob(body)
            if change is None:
                return self._answer(400)
            self.sim.knob(*change)
            return self._answer(204)
        event = parse_input(body)
        if event is None:
            return self._answer(400)
        self.sim.push(event)
        self._answer(204)
