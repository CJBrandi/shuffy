"""How a command reaches a shuffy that is running."""

import json
import socket
import stat
import tempfile
import threading
import time
from pathlib import Path

import pytest
from helpers import write_app

from shuffy.core import command
from shuffy.core.command import CommandServer, ask
from shuffy.store import Store, find_apps

SAVES = """
from shuffy import App
app = App()
print("open", {version!r}, flush=True)
@app.on_close
def close(): app.data.save("score", 7)
@app.on_draw
def draw(screen): screen.text(0, 0, {version!r})
app.run()
"""


class World:
    """A core with a store, a command socket, and a thread to ask from."""

    def __init__(self, tmp, rig, monkeypatch):
        self.tmp, self.store = tmp, Store(tmp / "root")
        write_app(tmp / "system" / "own", SAVES.format(version="own"), name="Own", app_id="shuffy.own")
        self.rig = rig(*self.apps())
        self.core = self.rig.core
        self.path = self.rig.short / "c.sock"
        self.server = CommandServer(self.path, self.core, self.rig.runner, self.apps)
        self.server.start()

    def apps(self):
        return find_apps(self.tmp / "system", self.store)

    def put(self, version="1.0.0", app_id="test.snake", name="Snake"):
        with self.store.changing():
            place = self.store.new_place()
            write_app(place / "app", SAVES.format(version=version), name=name, app_id=app_id)
            return self.store.switch(place, "file")

    def remove(self, app_id="test.snake"):
        with self.store.changing():
            self.store.remove(app_id)

    def ask(self, do, app=None, seconds=8.0):
        out = []
        t = threading.Thread(target=lambda: out.append(ask(self.path, do, app)), daemon=True)
        t.start()
        self.rig.until(lambda: not t.is_alive(), seconds)
        return out[0]

    @property
    def names(self):
        return [a.name for a in self.core.apps]

    def opened(self, version):
        self.rig.until(self.rig.said(f"open {version}"))
        self.rig.until(lambda: self.core._greeted)


@pytest.fixture
def world(tmp_path, rig, monkeypatch):
    w = World(tmp_path, rig, monkeypatch)
    yield w
    w.server.stop()
    assert not w.path.exists()


def test_new_app_appears_and_can_be_started(world):
    world.put()
    assert world.names == ["Own"]
    assert world.ask("apps_changed") == {"ok": True}
    assert world.names == ["Own", "Snake"]
    assert world.ask("run", "snake") == {"ok": True, "name": "Snake"}
    world.opened("1.0.0")
    assert world.core.front.id == "test.snake"


def test_status_and_logs(world):
    assert world.ask("status") == {"ok": True, "open": None, "apps": 1}
    assert world.ask("logs") == {"ok": True, "name": None, "lines": []}
    world.ask("run", "own")
    world.opened("own")
    assert world.ask("status") == {"ok": True, "open": "Own", "apps": 1}
    assert world.ask("logs") == {"ok": True, "name": "Own", "lines": ["open own"]}
    world.put()
    world.ask("apps_changed")
    reply = world.ask("logs", "snake")
    assert not reply["ok"] and "Snake" in reply["error"]


def test_updated_app_in_front_saves_and_closes(world):
    world.put()
    world.ask("apps_changed")
    world.ask("run", "snake")
    world.opened("1.0.0")
    world.put("2.0.0")
    assert world.ask("apps_changed")["ok"]
    assert world.core.front is None and world.core.menu.notice == "Snake was updated"
    assert not world.rig.runner.running()
    assert (world.tmp / "data" / "test.snake").is_dir() and any((world.tmp / "data" / "test.snake").iterdir())
    world.ask("run", "snake")
    world.opened("2.0.0")


def test_removed_app_in_front_has_ended_when_the_answer_comes(world):
    world.put()
    world.ask("apps_changed")
    world.ask("run", "snake")
    world.opened("1.0.0")
    world.remove()
    assert world.ask("apps_changed")["ok"]
    assert not world.rig.runner.running() and world.names == ["Own"]
    assert world.core.menu.notice == "Snake was removed"


def test_other_app_in_front_goes_on(world):
    world.ask("run", "own")
    world.opened("own")
    world.put()
    assert world.ask("apps_changed")["ok"]
    assert world.core.front.id == "shuffy.own" and world.rig.runner.running()


def test_unknown_app_and_wrong_messages(world):
    for do, app in (("run", "nothing"), ("run", None), ("logs", "nothing"), ("dance", None)):
        reply = world.ask(do, app)
        assert reply["ok"] is False and reply["error"] and "\n" not in reply["error"]


def talk(path, data, close=False):
    s = socket.socket(socket.AF_UNIX)
    s.connect(str(path))
    try:
        s.sendall(data)
    except OSError:
        pass
    if close:
        s.close()
    return s


@pytest.mark.parametrize("data", [b"", b'{"do": "sta', b"x" * 10_000_000, b"rubbish\n", b"[]\n", b'{"do": 5}\n', b"\xff\n",
                                  b"[" * 3000 + b"\n", b'{"do": "run", "app": ["x"]}\n'], ids=range(9))
def test_silent_or_rude_client_blocks_nothing(world, monkeypatch, data):
    monkeypatch.setattr(command, "SILENCE_S", 0.3)
    s = talk(world.path, data)
    begin = time.monotonic()
    assert world.ask("status")["ok"] and time.monotonic() - begin < 0.25
    s.settimeout(2)
    try:
        answer = s.recv(1000)
    except ConnectionError:
        answer = b""
    assert answer == b"" or json.loads(answer)["ok"] is False
    s.close()
    talk(world.path, data, close=True)
    assert world.ask("status")["ok"]


def test_many_silent_clients(world, monkeypatch):
    monkeypatch.setattr(command, "SILENCE_S", 0.5)
    many = [talk(world.path, b"") for _ in range(40)]
    assert world.ask("status")["ok"]
    assert threading.active_count() < 25
    for s in many:
        s.close()


def test_only_the_user_may_ask(world):
    assert stat.S_IMODE(world.path.stat().st_mode) == 0o600


def test_an_app_may_not_ask(world):
    code = f"""
from shuffy import App
from shuffy.core.command import ask
from pathlib import Path
app = App()
print("answer", ask(Path({str(world.path)!r}), "status"), flush=True)
app.run()
"""
    write_app(world.tmp / "system" / "sly", code, name="Sly", app_id="shuffy.sly")
    world.ask("apps_changed")
    world.ask("run", "sly")
    world.rig.until(lambda: any("answer" in line for line in world.rig.runner.log()))
    assert "apps" not in "".join(world.rig.runner.log())


def test_nobody_there(tmp_path):
    assert ask(tmp_path / "nothing.sock", "status") is None
    assert ask(Path("/tmp") / ("x" * 200), "status") is None


def test_socket_left_by_a_crash_is_replaced(rig):
    r = rig()
    path = r.short / "c.sock"
    left = socket.socket(socket.AF_UNIX)
    left.bind(str(path))
    left.close()
    assert path.exists() and ask(path, "status") is None
    server = CommandServer(path, r.core, r.runner, list)
    server.start()
    server.stop()


def test_second_shuffy_leaves_the_first_alone(world):
    second = CommandServer(world.path, world.core, world.rig.runner, list)
    with pytest.raises(OSError, match="already"):
        second.start()
    second.stop()
    assert world.ask("status")["ok"]


def test_too_long_path(rig):
    r = rig()
    with tempfile.TemporaryDirectory() as folder:
        server = CommandServer(Path(folder) / ("x" * 120), r.core, r.runner, list)
        with pytest.raises(OSError):
            server.start()
        server.stop()


def test_core_that_does_not_answer(world, monkeypatch):
    monkeypatch.setattr(command, "ANSWER_S", 0.2)
    reply = ask(world.path, "status")               # nobody runs the core meanwhile
    assert reply["ok"] is False and "does not answer" in reply["error"]


def test_where_the_socket_is(tmp_path, monkeypatch):
    monkeypatch.setattr(command, "DEVICE", tmp_path / "device")
    assert command.command_path(Path("/var/lib/shuffy")) == Path("/var/lib/shuffy/command.sock")
    (tmp_path / "device").touch()
    assert command.command_path(Path("/var/lib/shuffy")) == Path("/run/shuffy/command.sock")
    assert command.command_path(tmp_path) == tmp_path / "command.sock"


def test_socket_belongs_to_the_group(rig, tmp_path, monkeypatch):
    """Who is in the group shuffy may use the command without sudo."""
    done = []
    monkeypatch.setattr(command.shutil, "chown", lambda path, group: done.append((Path(path).name, group)))
    r = rig()
    with tempfile.TemporaryDirectory() as folder:
        server = CommandServer(Path(folder) / "c.sock", r.core, r.runner, list, group="shuffy")
        server.start()
        assert done == [("c.sock", "shuffy")] and (Path(folder) / "c.sock").stat().st_mode & 0o777 == 0o660
        server.stop()
        monkeypatch.setattr(command.shutil, "chown", lambda path, group: (_ for _ in ()).throw(LookupError(group)))
        server.start()          # there is no such group: only root then
        assert (Path(folder) / "c.sock").stat().st_mode & 0o777 == 0o600
        server.stop()
