"""D-Bus, over a real socket. The other end is a pretend bus; tests/real has the real one."""

import contextlib
import re
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest
from jeepney import HeaderFields, MessageType, Parser, new_error, new_method_call, new_method_return, new_signal, DBusAddress

from shuffy.bus import Bus, BusError

SOFTWARE = Path(__file__).parents[2]
BUS = "org.freedesktop.DBus"


class FakeBus:
    """One program is on it besides us: "org.box" with the unique name :1.9."""

    def __init__(self, path):
        self.path, self.asked, self.back = path, [], []
        self.start()

    def start(self):
        Path(self.path).unlink(missing_ok=True)
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(str(self.path))
        self.server.listen()
        self.client = None
        self.serial, self.lock = 100, threading.Lock()
        threading.Thread(target=self._serve, args=(self.server,), daemon=True).start()

    def stop(self):
        self.server.close()
        Path(self.path).unlink(missing_ok=True)
        if self.client:
            with contextlib.suppress(OSError):      # we may have closed it already
                self.client.shutdown(socket.SHUT_RDWR)

    def _serve(self, server):
        try:
            client, _ = server.accept()
        except OSError:
            return
        client.recv(1)
        line = b""
        while not line.endswith(b"\r\n"):
            line += client.recv(1)
        client.sendall(b"OK 1234\r\n")
        line = b""
        while not line.endswith(b"BEGIN\r\n"):
            line += client.recv(1)
        self.client, parser = client, Parser()
        while data := client.recv(4096):
            for m in parser.feed(data):
                if m.header.message_type is MessageType.method_call:
                    self._answer(m)
                else:
                    self.back.append(m)

    def send(self, message):
        with self.lock:
            self.serial += 1
            self.client.sendall(message.serialise(self.serial))

    def signal(self, path, interface, member, signature="", body=(), sender=":1.9"):
        m = new_signal(DBusAddress(path, interface=interface), member, signature, body)
        m.header.fields[HeaderFields.sender] = sender
        self.send(m)

    def _answer(self, m):
        fields = m.header.fields
        member = fields[HeaderFields.member]
        self.asked.append((member, m.body))
        if member == "Hello":
            self.send(new_method_return(m, "s", (":1.5",)))
        elif member == "AddMatch":
            self.send(new_method_return(m))
        elif member == "GetNameOwner":
            self.send(new_method_return(m, "s", (":1.9",)) if m.body == ("org.box",) else new_error(m, BUS + ".Error.NameHasNoOwner"))
        elif member == "Echo":
            self.send(new_method_return(m, fields.get(HeaderFields.signature, ""), m.body))
        elif member == "Get":
            self.send(new_method_return(m, "v", (("s", "secret of " + m.body[1]),)))
        elif member == "GetManagedObjects":
            self.send(new_method_return(m, "a{oa{sa{sv}}}", ({"/a": {"org.X": {"N": ("i", 3), "L": ("as", ["u"]), "S": ("(sv)", ("a", ("u", 1)))}}},)))
        elif member == "Fail":
            self.send(new_error(m, "org.box.Error.No", "s", ("the password is hunter2",)))


@pytest.fixture(autouse=True)
def mac(monkeypatch):
    """jeepney greets a bus as on BSD, which macOS refuses. shuffy itself runs on Linux."""
    monkeypatch.delattr(socket, "SCM_CREDS", raising=False)


@pytest.fixture
def world():
    with tempfile.TemporaryDirectory(prefix="shf", dir="/tmp") as folder:      # short: the name of a socket has a limit
        fake = FakeBus(Path(folder) / "bus")
        bus = Bus(f"unix:path={fake.path}", again_s=0.05)
        yield bus, fake
        bus.close()
        fake.stop()


def until(condition):
    end = time.monotonic() + 3
    while not condition():
        assert time.monotonic() < end, "it did not happen"
        time.sleep(0.005)


def echo(bus, signature, *args, **options):
    return bus.call("org.box", "/box", "org.box.Box", "Echo", signature, args, **options)


def test_call_gives_plain_values(world):
    bus, _ = world
    settings = {"wifi": {"ssid": ("ay", b"\xff caf\xc3\xa9"), "on": ("b", True), "more": ("a{sv}", {"x": ("av", [("u", 5), ("s", "y")])})}}
    assert echo(bus, "a{sa{sv}}os", settings, "/a", "b") == (
        {"wifi": {"ssid": b"\xff caf\xc3\xa9", "on": True, "more": {"x": [5, "y"]}}}, "/a", "b")
    assert echo(bus, "(sv)", ("s", ("s", "s"))) == (("s", "s"),)
    assert echo(bus, "") == ()
    assert bus.get("org.box", "/box", "org.box.Box", "Name") == "secret of Name"
    assert bus.objects("org.box") == {"/a": {"org.X": {"N": 3, "L": ["u"], "S": ("a", 1)}}}


def test_set(world):
    bus, fake = world
    with pytest.raises(BusError) as caught:
        bus.set("org.box", "/box", "org.box.Box", "On", "b", True, timeout=0.1)
    assert caught.value.name == "timeout" and fake.asked[-1] == ("Set", ("org.box.Box", "On", ("b", True)))


def test_error_has_its_name_and_not_its_text(world):
    bus, _ = world
    with pytest.raises(BusError) as caught:
        bus.call("org.box", "/box", "org.box.Box", "Fail")
    assert caught.value.name == "org.box.Error.No" and "hunter2" not in str(caught.value) + repr(caught.value)


def test_no_answer_ends_in_time(world):
    bus, _ = world
    echo(bus, "")
    begin = time.monotonic()
    with pytest.raises(BusError) as caught:
        bus.call("org.box", "/box", "org.box.Box", "Silent", timeout=0.2)
    assert caught.value.name == "timeout" and time.monotonic() - begin < 0.5


def test_no_bus_at_all():
    bus = Bus("unix:path=/tmp/shf-nothing-here")
    begin = time.monotonic()
    with pytest.raises(BusError) as caught:
        echo(bus, "")
    assert caught.value.name == "gone" and time.monotonic() - begin < 0.5
    bus.close()


def test_calls_from_several_threads(world):
    bus, _ = world
    wrong = []

    def work(n):
        for i in range(50):
            if echo(bus, "u", n * 1000 + i) != (n * 1000 + i,):
                wrong.append((n, i))
    threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    [t.start() for t in threads], [t.join(10) for t in threads]
    assert not wrong and not any(t.is_alive() for t in threads)


def test_listen_and_a_callback_that_fails(world, caplog):
    bus, fake = world
    heard = []

    def callback(path, interface, member, args):
        heard.append((path, interface, member, args))
        if member == "Bad":
            raise ValueError("secret")
        if member == "Ask":
            heard.append(echo(bus, "s", "inside"))      # a callback may ask something itself
    bus.listen("org.box", callback)
    until(lambda: heard == [("", "", "restarted", ())])
    fake.signal("/box", "org.box.Box", "Bad")
    fake.signal("/box", "org.box.Box", "Other", sender=":1.77")
    fake.signal("/box", "org.box.Box", "Ask", "v", (("s", "x"),))
    until(lambda: len(heard) == 4)
    assert heard[1:] == [("/box", "org.box.Box", "Bad", ()), ("/box", "org.box.Box", "Ask", ("x",)), ("inside",)]
    assert "secret" not in caplog.text


def test_a_service_that_restarts(world):
    bus, fake = world
    heard = []
    bus.listen("org.box", lambda *event: heard.append(event[2]))
    until(lambda: heard == ["restarted"])
    fake.signal("/org/freedesktop/DBus", BUS, "NameOwnerChanged", "sss", ("org.box", ":1.9", ""), sender=BUS)
    fake.signal("/org/freedesktop/DBus", BUS, "NameOwnerChanged", "sss", ("org.box", "", ":1.20"), sender=BUS)
    until(lambda: heard == ["restarted"] * 3)
    fake.signal("/box", "org.box.Box", "New", sender=":1.20")
    fake.signal("/box", "org.box.Box", "Old", sender=":1.9")
    fake.signal("/box", "org.box.Box", "End", sender=":1.20")
    until(lambda: heard[-1] == "End")
    assert heard[3:] == ["New", "End"]


def test_a_service_that_is_not_there_yet(world):
    bus, fake = world
    heard = []
    bus.listen("org.late", lambda *event: heard.append(event[2]))
    until(lambda: heard == ["restarted"])
    fake.signal("/org/freedesktop/DBus", BUS, "NameOwnerChanged", "sss", ("org.late", "", ":1.30"), sender=BUS)
    fake.signal("/late", "org.late.X", "Hello", sender=":1.30")
    until(lambda: heard == ["restarted", "restarted", "Hello"])


def test_bus_goes_away_and_comes_back(world):
    bus, fake = world
    heard, errors = [], []
    bus.listen("org.box", lambda *event: heard.append(event[2]))
    until(lambda: heard == ["restarted"])

    def wait():
        try:
            bus.call("org.box", "/box", "org.box.Box", "Silent", timeout=5)
        except BusError as exc:
            errors.append(exc.name)
    waiting = threading.Thread(target=wait)
    waiting.start()
    until(lambda: fake.asked[-1][0] == "Silent")
    fake.stop()
    waiting.join(1)
    assert errors == ["gone"]
    until(lambda: heard == ["restarted"] * 2)
    with pytest.raises(BusError):
        echo(bus, "")
    fake.start()
    until(lambda: heard == ["restarted"] * 3)
    assert echo(bus, "s", "again") == ("again",)
    fake.signal("/box", "org.box.Box", "New")
    until(lambda: heard[-1] == "New")


def test_provide(world):
    bus, fake = world
    called = []

    def handler(member, args):
        called.append((member, args))
        if member == "No":
            raise BusError("org.bluez.Error.Rejected")
    bus.provide("/shuffy/agent", "org.bluez.Agent1", handler)
    echo(bus, "")
    for path, member in (("/shuffy/agent", "Yes"), ("/shuffy/agent", "No"), ("/other", "Yes")):
        m = new_method_call(DBusAddress(path, ":1.5", "org.bluez.Agent1"), member, "o", ("/dev",))
        m.header.fields[HeaderFields.sender] = ":1.9"
        fake.send(m)
    until(lambda: len(fake.back) == 3)
    assert called == [("Yes", ("/dev",)), ("No", ("/dev",))]
    assert [m.header.fields.get(HeaderFields.error_name) for m in fake.back] == [
        None, "org.bluez.Error.Rejected", BUS + ".Error.UnknownMethod"]


def test_close_ends_a_call_and_everything(world):
    bus, fake = world
    before = threading.active_count()
    echo(bus, "")
    bus.close()
    with pytest.raises(BusError):
        echo(bus, "")
    until(lambda: threading.active_count() <= before)


def test_only_this_file_imports_jeepney():
    found = [p.relative_to(SOFTWARE).as_posix() for folder in ("shuffy", "apps") for p in (SOFTWARE / folder).rglob("*.py")
             if re.search(r"^\s*(import|from) jeepney", p.read_text(), re.M)]
    assert found == ["shuffy/bus.py"]
