"""The Drop app: a phone on the same network sends files to shuffy.

The shared-folder library (app.files) is stood in for by STANDIN below, which keeps the same promises.
"""

import errno
import http.client
import json
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote

import pytest
from helpers import APPS, on_screen
from PIL import Image

from shuffy import files as shared_files
from shuffy.manifest import load_manifest
from shuffy.sdk.screen import Screen

APP = APPS / "drop"
sys.path.insert(0, str(APP))
import receive  # noqa: E402

# Written as text, because the app under test runs in a process of its own and needs it too
STANDIN = '''
import os
from collections import namedtuple
from pathlib import Path

Entry = namedtuple("Entry", "name size is_folder")


class FilesError(Exception):
    pass


class FileTaken(FilesError):
    pass


class _Writing:
    def __init__(self, target, files, exclusive):
        self.target, self.files, self.exclusive = target, files, exclusive
        if exclusive and self._there():
            raise FileTaken("There is a file of that name")
        files.parts += 1
        self.part = target.with_name(f".part-{files.parts}")
        self.file = self.part.open("wb")
        self.closed = False

    def _there(self):
        return self.target.exists() or self.target.is_symlink()

    def write(self, data):
        self.files.writes.append(len(data))
        if self.files.broken:
            raise self.files.broken
        return self.file.write(data)

    def close(self):
        if self.closed:
            return
        self.file.close()
        if self.exclusive and self._there():
            raise FileTaken("There is a file of that name")       # the part stays, for save_as
        os.replace(self.part, self.target)
        self.closed = True

    def save_as(self, name):
        self.target = self.target.with_name(name)
        self.close()

    def discard(self):
        if not self.closed:
            self.file.close()
            self.part.unlink()
            self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, kind, value, trace):
        try:
            if kind is None:
                self.close()
        finally:
            self.discard()


class Files:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.room = 10 ** 9         # what free() says
        self.broken = None          # raised by write()
        self.writes = []            # sizes
        self.parts = 0

    def _path(self, path):
        target = (self.root / path).resolve()
        if not target.is_relative_to(self.root.resolve()):
            raise FilesError("That is not in the shared folder")
        return target

    def list(self, folder=""):
        try:
            found = sorted(self._path(folder).iterdir())
        except OSError:
            raise FilesError("There is no such folder") from None
        return [Entry(p.name, p.stat().st_size, p.is_dir()) for p in found if not p.name.startswith(".") and not p.is_symlink()]

    def open(self, path, mode="rb"):
        if mode not in ("wb", "xb"):
            return self._path(path).open(mode)
        folder, _, name = path.rpartition("/")
        target = self._path(folder) / name          # the name itself, also if it is a link
        target.parent.mkdir(parents=True, exist_ok=True)
        if mode == "wb" and target.is_symlink():
            raise FilesError("That is not a file")
        return _Writing(target, self, mode == "xb")

    def free(self):
        return self.room
'''

standin: dict = {"__name__": "standin"}
exec(STANDIN, standin)
Files = standin["Files"]

CODE = "123456"


@pytest.fixture
def files(tmp_path):
    return Files(tmp_path / "shared")


@pytest.fixture
def server(files):
    r = receive.Receiver(files)
    r.code = CODE
    r.start(0)
    yield r
    r.stop()


def everything(files) -> list[str]:
    """All files on the card, hidden and half ones too."""
    return sorted(str(p.relative_to(files.root)) for p in files.root.rglob("*") if p.is_file())


def host(server):
    return f"127.0.0.1:{server.port}"


def ask(server, method, path, body=None, **headers):
    c = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    try:
        c.request(method, path, body=body, headers={k.replace("_", "-"): v for k, v in headers.items()})
        answer = c.getresponse()
        return answer.status, dict(answer.getheaders()), answer.read()
    finally:
        c.close()


def upload(server, name, content=b"x", code=CODE, **headers):
    if code is not None:
        headers["X_Shuffy_Code"] = code
    status, _, body = ask(server, "POST", "/upload?name=" + quote(name, safe=""), content, **headers)
    return status, json.loads(body)


def raw(server, head: str, body=b""):
    """A request written by hand. head: lines without the last empty one."""
    s = socket.create_connection(("127.0.0.1", server.port), timeout=5)
    s.sendall(head.replace("\n", "\r\n").encode() + b"\r\n\r\n" + body)
    return s


def start_upload(server, name, length, part=b""):
    return raw(server, f"POST /upload?name={quote(name)} HTTP/1.1\nHost: {host(server)}\n"
                       f"X-Shuffy-Code: {CODE}\nContent-Length: {length}", part)


def reply(s) -> bytes:
    data = b""
    while part := s.recv(65536):
        data += part
    s.close()
    return data


def until(condition, seconds=5.0):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


# -- the code -------------------------------------------------------------------------------------

def test_a_new_random_code_each_time(files):
    codes = {receive.Receiver(files).code for _ in range(20)}
    assert len(codes) > 15 and all(len(c) == 6 and c.isdigit() for c in codes)


def test_code_is_compared_in_constant_time(server, monkeypatch):
    seen = []
    real = receive.hmac.compare_digest
    monkeypatch.setattr(receive.hmac, "compare_digest", lambda a, b: seen.append((a, b)) or real(a, b))
    upload(server, "a.mp3", code="000000")
    assert seen == [(b"000000", CODE.encode())]


@pytest.mark.parametrize("code", [None, "", "000000", "12345", "1234567", "12345\xe9"])
def test_nothing_is_accepted_without_the_code(server, files, code):
    status, body = upload(server, "a.mp3", code=code)
    assert status == 401 and body["error"] and everything(files) == []


def test_checking_the_code(server):
    assert ask(server, "POST", "/check", b"", X_Shuffy_Code=CODE)[0] == 200
    assert ask(server, "POST", "/check", b"", X_Shuffy_Code="999999")[0] == 401


def test_too_many_wrong_guesses_lock_it(server, files):
    for i in range(receive.GUESSES):
        assert upload(server, "a.mp3", code=f"{i:06}")[0] == 401
    status, body = upload(server, "a.mp3")          # the right one, too late
    assert status == 429 and body["error"] and everything(files) == []
    assert server.status().locked
    old = server.code
    server.new_code()
    assert server.code != old and not server.status().locked
    assert upload(server, "a.mp3", code=server.code)[0] == 200


def test_no_code_is_not_a_guess(server):
    for _ in range(receive.GUESSES + 1):
        upload(server, "a.mp3", code=None)
    assert not server.status().locked


# -- receiving ------------------------------------------------------------------------------------

def test_music_goes_to_the_music_folder_the_rest_beside_it(server, files):
    song = bytes(range(256)) * 12000            # 3 MB
    assert upload(server, "Song.MP3", song) == (200, {"name": "Song.MP3"})
    assert upload(server, "notes.txt", b"hello") == (200, {"name": "notes.txt"})
    assert (files.root / "music" / "Song.MP3").read_bytes() == song
    assert everything(files) == ["music/Song.MP3", "notes.txt"]


def test_an_empty_file(server, files):
    assert upload(server, "empty.txt", b"")[0] == 200
    assert (files.root / "empty.txt").stat().st_size == 0


def test_in_small_pieces(server, files):
    upload(server, "big.flac", b"z" * 5_000_000)
    assert max(files.writes) <= 65536


def test_never_overwrites(server, files):
    assert [upload(server, "a.mp3", t)[1]["name"] for t in (b"1", b"2", b"3")] == ["a.mp3", "a (2).mp3", "a (3).mp3"]
    assert (files.root / "music" / "a.mp3").read_bytes() == b"1"
    (files.root / "music" / "B.ogg").write_bytes(b"old")
    assert upload(server, "b.OGG")[1]["name"] == "b (2).OGG"       # also with other capitals
    assert upload(server, "music")[1]["name"] == "music (2)"       # there is a folder of that name


def test_several_at_once_also_with_the_same_name(server, files):
    one, two = start_upload(server, "s.mp3", 4, b"aa"), start_upload(server, "s.mp3", 4, b"bb")
    until(lambda: server.status().active == 2 and sum(u.received for u in server._uploads) == 4)
    one.sendall(b"aa"), two.sendall(b"bb")
    assert b" 200 " in reply(one) and b" 200 " in reply(two)
    assert sorted((files.root / "music" / n).read_bytes() for n in ("s.mp3", "s (2).mp3")) == [b"aaaa", b"bbbb"]
    s = server.status()
    assert (s.active, s.done, s.failed) == (0, 2, 0)


def test_progress_is_that_of_the_file_that_is_named(server):
    upload(server, "done.txt", b"d" * 500)
    one = start_upload(server, "one.txt", 1000, b"a" * 900)
    until(lambda: server.status().received == 900)
    two = start_upload(server, "two.txt", 5000, b"b" * 100)
    until(lambda: server.status().active == 2 and sum(u.received for u in server._uploads) == 1000)
    s = server.status()
    assert (s.name, s.received, s.total, s.done) == ("one.txt", 900, 1000, 1)
    one.sendall(b"a" * 100)
    reply(one)
    s = server.status()
    assert (s.name, s.received, s.total) == ("two.txt", 100, 5000)
    two.close()


@pytest.mark.parametrize("appear", [1, 2])
def test_a_file_that_appears_while_sending_is_not_replaced(server, files, appear):
    s = start_upload(server, "s.mp3", 4, b"aa")
    until(lambda: server.status().received == 2)
    for name in ("s.mp3", "s (2).mp3")[:appear]:
        (files.root / "music" / name).write_bytes(b"by SSH")
    s.sendall(b"aa")
    assert f's ({appear + 1}).mp3'.encode() in reply(s)
    assert (files.root / "music" / "s.mp3").read_bytes() == b"by SSH"
    assert (files.root / "music" / f"s ({appear + 1}).mp3").read_bytes() == b"aaaa"
    assert len(everything(files)) == appear + 1 and server.status().failed == 0


def test_a_name_taken_by_a_link_gets_a_number(server, files, tmp_path):
    (tmp_path / "other").write_bytes(b"keep")
    (files.root / "music").mkdir()
    (files.root / "music" / "a.mp3").symlink_to(tmp_path / "other")
    assert upload(server, "a.mp3", b"new") == (200, {"name": "a (2).mp3"})
    assert (tmp_path / "other").read_bytes() == b"keep" and (files.root / "music" / "a.mp3").is_symlink()


def test_counting_starts_again_after_it_was_seen(server):
    upload(server, "a.mp3")
    assert server.status().done == 1 and server.status().last == "a.mp3"
    server.clear()
    s = server.status()
    assert (s.done, s.failed, s.last, s.problem) == (0, 0, "", "")


@pytest.mark.parametrize("sent, saved", [
    ("song.mp3", "song.mp3"),
    ("../../etc/passwd", "passwd"),
    ("..\\..\\boot\\config.txt", "config.txt"),
    ("/etc/shadow", "shadow"),
    (".hidden", "hidden"),
    ("...", "file"),
    ("..", "file"),
    ("", "file"),
    ("a/", "file"),
    ("a\x00b\nc\td\x7f.mp3", "abcd.mp3"),
    ("evil\u202e3pm.exe", "evil3pm.exe"),
    ('what? "yes": <1|2>*.mp3', "what_ _yes__ _1_2__.mp3"),
    ("  spaced . ", "spaced"),
    ("Björk - Jóga.mp3", "Björk - Jóga.mp3"),
    ("Bjo\u0308rk.mp3", "Björk.mp3"),
    ("音楽 песня.mp3", "音楽 песня.mp3"),
    ("a\ud800b.mp3", "ab.mp3"),
])
def test_names_are_made_safe(sent, saved):
    assert receive.clean_name(sent) == saved


def test_very_long_names_keep_their_ending(server, files):
    for name in ("a" * 1000 + ".mp3", "音" * 500 + ".flac"):
        saved = upload(server, name)[1]["name"]
        assert len(saved.encode()) <= receive.NAME_BYTES and saved.endswith(name[-4:])
        assert upload(server, name)[1]["name"] != saved
    assert len(receive.clean_name("x." + "y" * 1000).encode()) <= receive.NAME_BYTES


def test_a_path_from_the_phone_stays_inside(server, files, tmp_path):
    assert upload(server, "../../outside.mp3")[0] == 200
    assert everything(files) == ["music/outside.mp3"]
    assert not list(tmp_path.glob("outside*"))


# -- things that go wrong -------------------------------------------------------------------------

@pytest.mark.parametrize("lines, status", [
    ("", 411),
    ("\nTransfer-Encoding: chunked", 411),
    ("\nContent-Length: 4\nTransfer-Encoding: chunked", 411),
    ("\nContent-Length: -1", 400),
    ("\nContent-Length: four", 400),
    ("\nContent-Length: 4\nContent-Length: 5", 400),
])
def test_without_a_proper_length(server, files, lines, status):
    s = raw(server, f"POST /upload?name=a.mp3 HTTP/1.1\nHost: {host(server)}\nX-Shuffy-Code: {CODE}{lines}")
    s.shutdown(socket.SHUT_WR)
    assert f" {status} ".encode() in reply(s) and everything(files) == []


def test_a_broken_connection_leaves_nothing(server, files):
    s = start_upload(server, "a.mp3", 1000, b"half")
    until(lambda: server.status().received == 4)
    s.close()
    until(lambda: server.status().failed == 1)
    assert everything(files) == [] and server.status().active == 0 and server.status().problem


def test_a_silent_connection_is_given_up(files, monkeypatch):
    monkeypatch.setattr(receive, "WAIT_S", 0.3)
    r = receive.Receiver(files)
    r.code = CODE
    r.start(0)
    try:
        s = start_upload(r, "a.mp3", 1000, b"half")
        until(lambda: r.status().failed == 1)
        assert everything(files) == []
        s.close()
    finally:
        r.stop()


def test_a_full_card_is_said_before_sending(server, files):
    files.room = receive.KEEP_FREE + 3
    status, body = upload(server, "a.mp3", b"four")
    assert status == 507 and "full" in body["error"] and everything(files) == []
    assert server.status().problem == body["error"]
    assert upload(server, "b.mp3", b"123")[0] == 200


def test_room_for_files_that_are_on_their_way(server, files):
    files.room = receive.KEEP_FREE + 1000
    s = start_upload(server, "a.mp3", 800, b"a")
    until(lambda: server.status().active == 1)
    assert upload(server, "b.mp3", b"b" * 800)[0] == 507
    s.close()


def test_a_card_that_fills_up_while_writing(server, files):
    files.broken = OSError(errno.ENOSPC, "No space left on device")
    status, body = upload(server, "a.mp3", b"x" * 300_000)
    assert status == 507 and "full" in body["error"] and everything(files) == []


def test_the_library_says_why(server, files):
    files.broken = standin["FilesError"]("The card cannot be written to")
    assert upload(server, "a.mp3") == (500, {"error": "The card cannot be written to"})
    files.broken = OSError(errno.EIO, "boom")
    assert upload(server, "a.mp3") == (500, {"error": "Could not save it"})
    assert everything(files) == []


def test_a_refused_big_file_still_gets_its_answer(server, files):
    """Closing at once would reach the browser as a broken connection, without the reason."""
    assert upload(server, "a.mp3", b"x" * 8_000_000, code="000000")[0] == 401


def test_stopping_leaves_nothing_half(files):
    r = receive.Receiver(files)
    r.code = CODE
    r.start(0)
    port = r.port
    s = start_upload(r, "a.mp3", 1000, b"half")
    until(lambda: r.status().received == 4)
    begun = time.monotonic()
    r.stop()
    assert time.monotonic() - begun < 1.5 and everything(files) == []
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1)
    s.close()


def connect(server):
    return socket.create_connection(("127.0.0.1", server.port), timeout=5)


def closed(s) -> bool:
    try:
        return s.recv(1) == b""
    except ConnectionResetError:
        return True


def test_not_endlessly_many_connections(server, monkeypatch):
    monkeypatch.setattr(receive, "PER_ADDRESS", 100)
    idle = [connect(server) for _ in range(receive.CONNECTIONS)]
    extra = connect(server)
    assert closed(extra)
    for s in (*idle, extra):
        s.close()


def test_one_address_cannot_take_all_connections(server):
    idle = [connect(server) for _ in range(receive.PER_ADDRESS)]
    extra = connect(server)
    assert closed(extra) and 6 <= receive.PER_ADDRESS <= receive.CONNECTIONS // 2
    for s in (*idle, extra):
        s.close()
    until(lambda: upload(server, "a.mp3")[0] == 200)


@pytest.mark.parametrize("sent", [b"G", b"POST /check HTTP/1.1\r\nX: "])
def test_one_byte_now_and_then_does_not_keep_a_connection(server, monkeypatch, sent):
    monkeypatch.setattr(receive, "HEADERS_S", 0.5)
    s = connect(server)
    s.sendall(sent)
    begun = time.monotonic()
    s.settimeout(0.1)
    while True:
        assert time.monotonic() - begun < 2, "still open"
        try:
            s.sendall(b"a")
            if closed(s):
                break
        except TimeoutError:
            pass
        except OSError:
            break
    s.close()


def test_a_long_upload_is_not_cut_off(server, files, monkeypatch):
    monkeypatch.setattr(receive, "HEADERS_S", 0.3)
    s = start_upload(server, "a.mp3", 4, b"aa")
    time.sleep(0.6)
    s.sendall(b"aa")
    assert b" 200 " in reply(s)


# -- other websites, and only uploading ------------------------------------------------------------

@pytest.mark.parametrize("wrong", ["evil.example", "evil.example:{port}", "127.0.0.1", "127.0.0.1:1", ""])
def test_only_under_its_own_address(server, files, wrong):
    wrong = wrong.format(port=server.port)
    assert ask(server, "GET", "/", Host=wrong)[0] == 403
    assert upload(server, "a.mp3", Host=wrong)[0] == 403 and everything(files) == []


def test_the_names_it_answers_to(server):
    server.set_address("192.168.1.23")
    for name in ("192.168.1.23", "localhost", "127.0.0.1", socket.gethostname().split(".")[0].lower() + ".local"):
        assert ask(server, "GET", "/", Host=f"{name}:{server.port}")[0] == 200
    server.set_address(None)
    assert ask(server, "GET", "/", Host=f"192.168.1.23:{server.port}")[0] == 403


@pytest.mark.parametrize("origin", ["http://evil.example", "null", "https://127.0.0.1:{port}", "http://localhost:{port}"])
def test_another_website_cannot_post(server, files, origin):
    assert upload(server, "a.mp3", Origin=origin.format(port=server.port))[0] == 403
    assert everything(files) == []


def test_its_own_page_can_post(server):
    assert upload(server, "a.mp3", Origin=f"http://{host(server)}")[0] == 200


def test_no_permission_for_other_websites(server):
    status, headers, _ = ask(server, "OPTIONS", "/upload", Origin="http://evil.example")
    assert status >= 400 and not any(h.lower().startswith("access-control") for h in headers)


@pytest.mark.parametrize("method, path", [
    ("GET", "/music/a.mp3"), ("GET", "/a.mp3"), ("GET", "/../secret"), ("GET", "/upload?name=a.mp3"),
    ("DELETE", "/music/a.mp3"), ("PUT", "/music/a.mp3"), ("POST", "/delete"), ("HEAD", "/music/a.mp3"),
])
def test_nothing_on_the_card_can_be_seen_or_removed(server, files, method, path):
    upload(server, "a.mp3", b"secret")
    status, _, body = ask(server, method, path, X_Shuffy_Code=CODE)
    assert status >= 400 and b"secret" not in body and b"a.mp3" not in body
    assert everything(files) == ["music/a.mp3"]


def test_the_page(server):
    status, headers, body = ask(server, "GET", "/")
    page = body.decode()
    assert status == 200 and headers["Content-Type"] == "text/html; charset=utf-8"
    assert CODE not in page and len(body) < 20_000
    for outside in ("http://", "https://", "src=", "<link", "@import", "url("):
        assert outside not in page
    assert "default-src 'none'" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff" and headers["Cache-Control"] == "no-store"
    assert "innerHTML" not in page          # names of files are only ever shown as text


# -- the address -----------------------------------------------------------------------------------

def test_no_network_no_address(monkeypatch):
    class Unreachable(socket.socket):
        def connect(self, address):
            raise OSError(errno.ENETUNREACH, "Network is unreachable")
    monkeypatch.setattr(receive.socket, "socket", Unreachable)
    assert receive.local_address() is None


def test_prefers_port_8080(files):
    first, second = receive.Receiver(files), receive.Receiver(files)
    first.start(), second.start()
    try:
        assert first.port != second.port and second.port > 1024
    finally:
        first.stop(), second.stop()


# -- the app --------------------------------------------------------------------------------------

# Starts the real app, with the stand-in for app.files, a known code and a network the test decides about
WRAPPER = '''
import os, runpy, secrets, sys
from pathlib import Path
import shuffy
sys.path[:0] = [APP, str(Path(__file__).parent)]
import receive, standin

codes = iter([123456, 654321, 222222])
secrets.randbelow = lambda n: next(codes)
real = shuffy.App.__init__

def init(self):
    real(self)
    self.files = standin.Files(SHARED)

shuffy.App.__init__ = init
address = Path(SHARED).parent / "address"
receive.local_address = lambda: address.read_text() or None if address.exists() else "192.168.1.23"
start = receive.Receiver.start

def told(self, *args):
    start(self, *args)
    print("port", self.port)

receive.Receiver.start = told
runpy.run_path(APP + "/main.py", run_name="__main__")
'''


def wrapped(folder: Path, shared: Path) -> Path:
    """The Drop app in a folder of its own, ready to start."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "standin.py").write_text(STANDIN)
    (folder / "run.py").write_text(WRAPPER.replace("APP", repr(str(APP))).replace("SHARED", repr(str(shared))))
    toml = (APP / "shuffy.toml").read_text(encoding="utf-8").replace('run = "main.py"', 'run = "run.py"')
    toml = "\n".join(line for line in toml.splitlines() if not line.startswith("icon"))
    (folder / "shuffy.toml").write_text(toml + "\n", encoding="utf-8")
    return folder


class Drop:
    def __init__(self, rig, tmp_path, address=None):
        self.files = Files(tmp_path / "shared")
        if address is not None:
            (tmp_path / "address").write_text(address)
        self.r = rig(load_manifest(wrapped(tmp_path / "drop", self.files.root)))
        self.r.core.launch("shuffy.drop")
        self.r.until(lambda: any(l.startswith("port ") for l in self.r.runner.log()))
        self.port = int(next(l for l in self.r.runner.log() if l.startswith("port ")).split()[1])
        self.code = CODE

    def big(self, text) -> bool:
        """Is this on the screen in double size?"""
        seen = Image.frombytes("1", (128, 64), self.r.shown[-1])
        word = Screen()
        word.text(0, 0, text, size=2)
        w, h = word.text_width(text, 2), 22
        want = word.image.crop((0, 0, w, h)).tobytes()
        return any(seen.crop((x, y, x + w, y + h)).tobytes() == want for y in range(65 - h) for x in range(129 - w))

    def sees(self, *texts, big=None):
        def there():
            return bool(self.r.shown) and all(on_screen(self.r.shown[-1], t) for t in texts) and (not big or self.big(big))
        self.r.until(there)


def test_the_manifest():
    app = load_manifest(APP)
    assert (app.id, app.name, set(app.permissions)) == ("shuffy.drop", "Drop", {"network", "files-write"})
    assert Image.open(APP / app.icon).size == (24, 24)


def test_shows_address_and_code_then_receives(rig, tmp_path):
    d = Drop(rig, tmp_path)
    d.sees(f"192.168.1.23:{d.port}", big=CODE)
    s = start_upload(d, "My Song.mp3", 1_000_000, b"a" * 500_000)
    d.sees("Receiving 1 file", "My Song.mp3", "50%")
    s.sendall(b"a" * 500_000)
    assert b" 200 " in reply(s)
    d.sees("Received 1 file", "My Song.mp3")
    d.r.controls.push("select")
    d.sees(f"192.168.1.23:{d.port}", big=CODE)


def test_says_what_went_wrong(rig, tmp_path):
    d = Drop(rig, tmp_path)
    d.sees(big=CODE)
    s = start_upload(d, "a.mp3", 1000, b"half")
    d.sees("Receiving 1 file")
    s.close()
    d.sees("Received 0 files", "1 failed", "The connection broke")


def test_wrong_code_too_often_then_a_new_code(rig, tmp_path):
    d = Drop(rig, tmp_path)
    d.sees(big=CODE)
    for i in range(receive.GUESSES):
        upload(d, "a.mp3", code="000000")
    d.sees("Wrong code too often", "Click: new code")
    d.r.controls.push("select")
    d.sees(big="654321")


def test_no_wifi_and_wifi_that_comes(rig, tmp_path):
    d = Drop(rig, tmp_path, address="")
    d.sees("No Wi-Fi")
    (tmp_path / "address").write_text("10.0.0.7")
    d.sees(f"10.0.0.7:{d.port}", big=CODE)


@pytest.mark.parametrize("leave", ["back", "home"])
def test_the_server_stops_with_the_app(rig, tmp_path, leave):
    d = Drop(rig, tmp_path)
    d.sees(big=CODE)
    s = start_upload(d, "a.mp3", 1000, b"half")
    d.sees("Receiving 1 file")
    d.r.controls.push(leave)
    d.r.until(lambda: not d.r.runner.running())
    assert everything(d.files) == [] and d.r.core.menu.notice == ""
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", d.port), timeout=1)
    s.close()


# -- with the real library, not the stand-in ----------------------------------------------------------

@pytest.mark.parametrize("music", ["outside", "inside", "missing"])
def test_with_the_real_library(tmp_path, music):
    """On a shuffy, music/ is a link to another folder; in the simulator it is a plain one, or not there yet."""
    root, songs = tmp_path / "shared", tmp_path / "songs"
    root.mkdir()
    if music == "outside":
        songs.mkdir()
        (root / "music").symlink_to(songs)
    elif music == "inside":
        (root / "music").mkdir()
    r = receive.Receiver(shared_files.Files(root, music=songs if music == "outside" else None, write=True))
    r.code = CODE
    r.start(0)
    try:
        for body in (b"one", b"two"):
            assert upload(r, "Song.mp3", body)[0] == 200
        assert upload(r, "notes.txt", b"text")[0] == 200
        s = start_upload(r, "half.mp3", 1000, b"half")
        s.close()
        end = time.monotonic() + 5
        while r.status().failed == 0:
            assert time.monotonic() < end
            time.sleep(0.01)
    finally:
        r.stop()
    place = songs if music == "outside" else root / "music"
    assert {p.name: p.read_bytes() for p in place.iterdir()} == {"Song.mp3": b"one", "Song (2).mp3": b"two"}
    assert (root / "notes.txt").read_bytes() == b"text"
