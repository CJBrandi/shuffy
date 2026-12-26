"""The web server a phone sends its files to. It only takes files in: nothing on the card can be
seen, fetched or removed through it.

Everything is checked in this order: our own address (Host), not another website (Origin), the
code, the length, the room on the card. Only then is anything written.
"""

import contextlib
import errno
import hmac
import json
import re
import secrets
import socket
import socketserver
import threading
import time
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PORTS = (8080, 8081, 8082, 0)       # 0: any free one. Below 1024 needs rights no app has
GUESSES = 10                        # wrong codes, then no more until there is a new code
WAIT_S = 30                         # a connection that is silent this long is broken
DRAIN_S = 5                         # how long what a refused phone still sends is read away
PIECE = 64 * 1024
CONNECTIONS = 16                    # each is a thread
PER_ADDRESS = 8                     # of them for one phone. A browser uses about 6
HEADERS_S = 10                      # from connecting to the end of the headers, however they trickle
TRIES = 100                         # names, when the library says one is taken
KEEP_FREE = 64 * 1024 * 1024        # never filled: the system is on the same card
NAME_BYTES = 180                    # a file name may have 255, the library may add to it
MUSIC = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wav", ".wma", ".aif", ".aiff"}
MUSIC_FOLDER = "music"
PAGE = Path(__file__).with_name("page.html")
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                               "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
}

FULL = "The card is full"
BROKEN = "The connection broke"


def local_address() -> str | None:
    """This computer's address in the network, or None without one. Nothing is sent to find it."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))         # an address for examples: only the way out is looked up
            address = s.getsockname()[0]
    except OSError:
        return None
    return None if address.startswith("127.") or address == "0.0.0.0" else address


def _split(name: str) -> tuple[str, str]:
    """"song.mp3" -> "song", ".mp3". An "ending" that is very long is none."""
    stem, dot, end = name.rpartition(".")
    return (stem, dot + end) if stem and len(end.encode()) <= 16 else (name, "")


def _fit(stem: str, end: str, limit: int) -> str:
    stem = stem[:limit]
    while len((stem + end).encode()) > limit:
        stem = stem[:-1]
    return (stem.rstrip(" .") or "file") + end


def clean_name(name: str) -> str:
    """What the phone calls a file, made into a plain name: no path, not hidden, nothing invisible."""
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    # two invisible characters stay: some scripts and emoji are spelled with them
    name = "".join(c for c in name if c in "\u200c\u200d"
                   or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"))
    name = re.sub(r'[<>:"|?*]', "_", unicodedata.normalize("NFC", name))     # Windows cannot copy these
    name = name.strip().strip(" .")
    return _fit(*_split(name), NAME_BYTES - 8) if name else "file"           # 8: room for " (9999)"


def _same(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def _numbered(name: str, taken: Iterable[str]) -> str:
    stem, end = _split(name)
    number, free = 1, name
    while _same(free) in taken:
        number += 1
        free = _fit(stem, f" ({number}){end}", NAME_BYTES)
    return free


def _why(exc: Exception) -> tuple[int, str]:
    """The answer for a file that could not be saved."""
    if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT):
        return 507, FULL
    if type(exc).__name__ == "FilesError":      # the library's own sentence, made for the screen
        return 500, str(exc)
    return 500, "Could not save it"


def _is_taken(exc: Exception) -> bool:
    return type(exc).__name__ == "FileTaken"    # something has that name already


class _Refused(Exception):
    def __init__(self, status: int, text: str):
        super().__init__(text)
        self.status = status


@dataclass
class _Upload:
    folder: str
    name: str
    length: int
    wanted: str             # the name before any number
    taken: set              # names in that folder that must not be chosen
    received: int = 0

    @property
    def path(self) -> str:
        return f"{self.folder}/{self.name}" if self.folder else self.name


@dataclass(frozen=True)
class Status:
    active: int         # files on their way
    done: int
    failed: int
    received: int       # bytes of the file in `name`
    total: int
    name: str           # one that is on its way
    last: str           # the last one that was saved
    problem: str        # why the last one that failed did
    locked: bool        # too many wrong codes


class Receiver:
    def __init__(self, files):
        self._files = files             # app.files, the shared folder
        self._lock = threading.Lock()
        self._uploads: list[_Upload] = []
        self._address: str | None = None
        self._server: _Server | None = None
        self.port = 0
        self.stopping = False
        self.new_code()
        self.clear()

    def new_code(self):
        with self._lock:
            self.code = f"{secrets.randbelow(10 ** 6):06}"
            self._wrong = 0

    def clear(self):
        """What has been received was seen: start counting again."""
        with self._lock:
            self._done = self._failed = 0
            self._last = self._problem = ""

    def set_address(self, address: str | None):
        self._address = address

    def status(self) -> Status:
        with self._lock:
            # the oldest one, so that what is shown does not change until it has arrived
            shown = self._uploads[0] if self._uploads else _Upload("", "", 0, "", set())
            return Status(len(self._uploads), self._done, self._failed, shown.received, shown.length,
                          shown.name, self._last, self._problem, self._wrong >= GUESSES)

    def start(self, port: int | None = None):
        ports = PORTS if port is None else (port,)
        for number in ports:
            try:
                self._server = _Server(("0.0.0.0", number), _Handler)
                break
            except OSError:
                if number == ports[-1]:
                    raise
        self._server.receiver = self
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()

    def stop(self):
        """No more connections, and what is on its way is thrown away."""
        self.stopping = True
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server.cut()
            self._server = None

    # -- for the handler ------------------------------------------------------------------------
    def hosts(self) -> set[str]:
        """The names our page may be asked for under. Another name is another website's trick."""
        names = [self._address, "localhost", "127.0.0.1", socket.gethostname().split(".")[0].lower() + ".local"]
        return {f"{n}:{self.port}" for n in names if n}

    def check_code(self, code: str | None):
        with self._lock:
            if self._wrong >= GUESSES:
                raise _Refused(429, "Too many wrong codes. Click the knob for a new one.")
            if code and hmac.compare_digest(code.encode(), self.code.encode()):
                return
            if code:
                self._wrong += 1
        raise _Refused(401, "Wrong code")

    def check_room(self, length: int):
        with self._lock:
            self._room(length)

    def _room(self, length: int):
        coming = sum(u.length - u.received for u in self._uploads)
        try:
            free = self._files.free()
        except Exception as exc:
            self._note(*_why(exc))
        if length + coming + KEEP_FREE > free:
            self._note(507, FULL)

    def _note(self, status: int, problem: str):
        """A file failed. Only called with the lock held."""
        self._failed += 1
        self._problem = problem
        raise _Refused(status, problem)

    def _begin(self, sent: str, length: int) -> _Upload:
        """Choose the folder and a name nothing else has, and keep it for this upload."""
        name = clean_name(sent)
        folder = MUSIC_FOLDER if _split(name)[1].lower() in MUSIC else ""
        with self._lock:
            self._room(length)
            try:
                entries = self._files.list("")
                taken = {_same(e.name) for e in entries}
                if folder:
                    exists = any(e.is_folder and e.name == folder for e in entries)
                    taken = {_same(e.name) for e in self._files.list(folder)} if exists else set()
                else:
                    taken.add(MUSIC_FOLDER)
            except Exception as exc:
                self._note(*_why(exc))
            upload = _Upload(folder, "", length, name, taken)
            upload.name = self._free_name(upload)
            self._uploads.append(upload)
            return upload

    def _free_name(self, upload: _Upload) -> str:
        """Only called with the lock held."""
        others = {_same(u.name) for u in self._uploads if u is not upload and u.folder == upload.folder}
        return _numbered(upload.wanted, upload.taken | others)

    def _other_name(self, upload: _Upload, tries: int):
        """The library says something has this name, which the list did not show: take the next one."""
        if tries >= TRIES:
            raise _Refused(500, "Could not save it")
        with self._lock:
            upload.taken.add(_same(upload.name))
            upload.name = self._free_name(upload)

    def _open(self, upload: _Upload):
        """A new file that replaces nothing."""
        for tries in range(1, TRIES + 1):
            try:
                return self._files.open(upload.path, "xb")
            except Exception as exc:
                if not _is_taken(exc):
                    raise
                self._other_name(upload, tries)

    def _save(self, upload: _Upload, file):
        """Give the complete file its name. It is kept until a free one is found."""
        save = file.close
        for tries in range(1, TRIES + 1):
            try:
                return save()
            except Exception as exc:
                if not _is_taken(exc):
                    raise
                self._other_name(upload, tries)
                save = lambda: file.save_as(upload.name)

    def receive(self, sent: str, length: int, read) -> str:
        """Save `length` bytes that come from read(size). Returns the name the file got."""
        upload = self._begin(sent, length)
        status, problem = 500, "Could not save it"
        try:
            # leaving this block with an exception throws the file away: no half files
            with self._open(upload) as file:
                while upload.received < length:
                    try:
                        data = read(min(PIECE, length - upload.received))
                    except OSError:
                        data = b""
                    if not data or self.stopping:
                        raise _Refused(400, BROKEN)
                    file.write(data)
                    with self._lock:
                        upload.received += len(data)
                self._save(upload, file)
            status = 200
        except _Refused as exc:
            status, problem = exc.status, str(exc)
        except Exception as exc:
            status, problem = _why(exc)
        finally:
            with self._lock:
                self._uploads.remove(upload)
                if status == 200:
                    self._done += 1
                    self._last = upload.name
                else:
                    self._failed += 1
                    self._problem = problem
        if status != 200:
            raise _Refused(status, problem)
        return upload.name


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    receiver: Receiver

    def __init__(self, address, handler):
        self._open: dict[socket.socket, str] = {}       # -> the address it comes from
        self._gone = threading.Condition()
        super().__init__(address, handler)

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)        # not HTTPServer's: it asks DNS for a name, which can take long
        self.server_name, self.server_port = self.server_address[:2]

    def process_request(self, request, client_address):
        with self._gone:
            if len(self._open) >= CONNECTIONS or list(self._open.values()).count(client_address[0]) >= PER_ADDRESS:
                request.close()
                return
            self._open[request] = client_address[0]
        super().process_request(request, client_address)

    def shutdown_request(self, request):
        super().shutdown_request(request)
        with self._gone:
            self._open.pop(request, None)
            self._gone.notify_all()

    def cut(self):
        """End every connection, and wait until each has thrown away what it had."""
        with self._gone:
            for connection in self._open:
                with contextlib.suppress(OSError):
                    connection.shutdown(socket.SHUT_RDWR)
            self._gone.wait_for(lambda: not self._open, 1.0)

    def handle_error(self, request, client_address):
        pass            # a phone that went away


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def setup(self):
        self.timeout = WAIT_S
        super().setup()
        self._late = False
        # a clock of its own: the timeout starts again with every byte
        self._clock = threading.Timer(HEADERS_S, self._too_slow)
        self._clock.daemon = True
        self._clock.start()

    def _too_slow(self):
        self._late = True
        with contextlib.suppress(OSError):
            self.connection.shutdown(socket.SHUT_RDWR)

    def parse_request(self):
        good = super().parse_request()
        self._clock.cancel()
        return good and not self._late

    def finish(self):
        self._clock.cancel()
        super().finish()

    def log_message(self, *args):
        pass

    def _send(self, status: int, content: bytes, kind: str):
        self.send_response(status)
        for name, value in {"Content-Type": kind, "Content-Length": str(len(content)), **HEADERS}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(content)

    def _json(self, status: int, **content):
        self._send(status, json.dumps(content).encode(), "application/json")

    def _our_address(self) -> str:
        host = (self.headers.get("Host") or "").lower()
        if host not in self.server.receiver.hosts():
            raise _Refused(403, "Open the address that shuffy shows")
        return host

    def do_GET(self):
        try:
            self._our_address()
        except _Refused as exc:
            return self._json(exc.status, error=str(exc))
        if self.path != "/":
            return self._json(404, error="There is nothing here")
        self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")

    def do_POST(self):
        receiver = self.server.receiver
        url = urlsplit(self.path)
        query = parse_qs(url.query, keep_blank_values=True, errors="replace")
        try:
            host = self._our_address()
            if self.headers.get("Origin", f"http://{host}").lower() != f"http://{host}":
                raise _Refused(403, "Another website may not send files")
            if url.path not in ("/check", "/upload"):
                raise _Refused(404, "There is nothing here")
            # a header of our own: a browser asks before another website may send one, and is told no
            receiver.check_code(self.headers.get("X-Shuffy-Code"))
            if url.path == "/check":
                size = query.get("size", [""])[0]
                if re.fullmatch("[0-9]{1,15}", size):
                    receiver.check_room(int(size))
                return self._json(200)
            name = receiver.receive(query.get("name", [""])[0], self._length(), self.rfile.read1)
            self._json(200, name=name)
        except _Refused as exc:
            self._json(exc.status, error=str(exc))
            self._drain()

    def _length(self) -> int:
        lengths = self.headers.get_all("Content-Length", [])
        if self.headers.get("Transfer-Encoding") or not lengths:
            raise _Refused(411, "The length of the file is missing")
        if len(lengths) > 1 or not re.fullmatch("[0-9]{1,15}", lengths[0]):
            raise _Refused(400, "The length of the file makes no sense")
        return int(lengths[0])

    def _drain(self):
        """Closing while the phone still sends would look to it like a broken connection, and it
        would not see why it was refused. So read on for a while and throw it away."""
        with contextlib.suppress(OSError):
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(1)
            end = time.monotonic() + DRAIN_S
            while time.monotonic() < end and self.rfile.read1(PIECE):
                pass
