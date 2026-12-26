import base64
import http.client
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
from helpers import APPS, write_app

from shuffy.cli import main
from shuffy.core.controls import Input
from shuffy.manifest import load_manifest
from shuffy.sim.server import SimServer

OURS = len(list(APPS.glob("*/shuffy.toml")))      # the apps that come with shuffy


@pytest.fixture
def server():
    pushed, knob = [], []
    s = SimServer(pushed.append, port=free_port(), knob=lambda what, value: knob.append((what, value)))
    s.pushed, s.knob_seen = pushed, knob
    s.start()
    yield s
    s.stop()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def request(s, method, path, body=None, **headers):
    c = http.client.HTTPConnection("127.0.0.1", s.port, timeout=5)
    c.request(method, path, body, headers)
    r = c.getresponse()
    return r.status, r.read()


class Events:
    def __init__(self, port):
        self.connection = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
        self.connection.request("GET", "/events")
        self.response = self.connection.getresponse()

    def next(self, kind):
        """The next event of this kind."""
        name = None
        while line := self.response.readline().decode():
            if line.startswith("event: "):
                name = line[7:].strip()
            elif line.startswith("data: ") and name == kind:
                return json.loads(line[6:])
        raise AssertionError("the stream ended")

    def frame(self):
        return base64.b64decode(self.next("frame"))

    def close(self):
        self.response.close()
        self.connection.close()


def test_page_events_and_input(server):
    server.show(b"\x01" * 1024)
    assert b"<canvas" in request(server, "GET", "/")[1]
    e = Events(server.port)
    assert e.frame() == b"\x01" * 1024
    server.show(b"\x02" * 1024)
    assert e.frame() == b"\x02" * 1024
    server.log("hello <b>")
    assert e.next("log") == "hello <b>"
    assert request(server, "POST", "/input", '{"name": "move", "value": 2}')[0] == 204
    assert request(server, "POST", "/input", '{"name": "back"}')[0] == 204
    assert server.pushed == [Input("move", 2), Input("back", 1)]
    e.close()


def test_reopened_page_gets_the_current_frame_and_log(server):
    server.show(b"\x01" * 1024)
    server.log("one")
    e = Events(server.port)
    e.frame()
    e.close()
    server.show(b"\x03" * 1024)
    e = Events(server.port)
    assert e.frame() == b"\x03" * 1024 and e.next("log") == "one"
    e.close()


def test_a_page_that_does_not_read_holds_nobody_up(server):
    e = Events(server.port)
    started = time.monotonic()
    for i in range(5000):
        server.show(bytes([i % 256]) * 1024)
    assert time.monotonic() - started < 2
    while e.frame() != bytes([4999 % 256]) * 1024:      # old frames are skipped, the last one arrives
        pass
    e.close()


@pytest.mark.parametrize("body", ['{"name": "Move!"}', '{"name": "move", "value": 1000}', '{"name": "move", "value": "1"}',
                                  '{"name": "move", "value": true}', '[]', 'nonsense', '', '{"name": 5}', "[" * 5000])
def test_bad_input_is_refused(server, body):
    assert request(server, "POST", "/input", body)[0] == 400 and server.pushed == []
    assert request(server, "GET", "/")[0] == 200


def test_other_sites_are_refused(server):
    good = '{"name": "move"}'
    assert request(server, "POST", "/input", good, Origin="https://example.com")[0] == 403
    assert request(server, "POST", "/input", good, Host="evil.test")[0] == 403
    assert request(server, "GET", "/", Host=f"evil.test:{server.port}")[0] == 403
    assert server.pushed == []
    assert request(server, "POST", "/input", good, Origin=f"http://localhost:{server.port}", Host=f"localhost:{server.port}")[0] == 204
    assert request(server, "GET", "/../../etc/passwd")[0] == 404


def test_taken_port_uses_the_next_one(server):
    second = SimServer(lambda e: None, port=server.port, knob=lambda what, value: None)
    second.start()
    assert server.port < second.port <= server.port + 20 and str(second.port) in second.url
    second.stop()


def test_listens_on_this_computer_only(server):
    assert server.address[0] == "127.0.0.1"


def test_new_makes_a_valid_app(tmp_path, capsys):
    assert main(["new", str(tmp_path / "My game")]) == 0
    m = load_manifest(tmp_path / "My game")
    assert (m.id, m.name) == ("com.example.my-game", "My game")
    assert "shuffy sim" in capsys.readouterr().out


def test_new_app_draws_something(rig, tmp_path):
    main(["new", str(tmp_path / "x")])
    r = rig(load_manifest(tmp_path / "x"))
    r.core.launch("com.example.x")
    r.until(lambda: r.core._greeted)
    count = len(r.shown)
    r.until(lambda: len(r.shown) > count)
    before = r.shown[-1]
    r.controls.push("move", 3)
    r.until(lambda: r.shown[-1] != before)
    assert any(before) and r.core.front is not None


def test_new_with_a_long_or_strange_name(tmp_path):
    for name in ("a" * 60, 'say "hi" \\ there', "漢字"):
        assert main(["new", str(tmp_path / name)]) == 0
        load_manifest(tmp_path / name)


def test_new_does_not_overwrite(tmp_path, capsys):
    (tmp_path / "notes.txt").write_text("mine")
    assert main(["new", str(tmp_path)]) == 1
    assert os.listdir(tmp_path) == ["notes.txt"] and "not empty" in capsys.readouterr().err


def test_broken_manifest_is_one_clear_line(tmp_path, capsys):
    write_app(tmp_path, "")
    (tmp_path / "shuffy.toml").write_text('id = "a.b"\n')
    assert main(["sim", str(tmp_path), "--no-browser"]) == 1
    err = capsys.readouterr().err
    assert "name is missing" in err and err.count("\n") == 1


def test_two_apps_with_the_same_id(tmp_path, capsys):
    write_app(tmp_path / "a", ""), write_app(tmp_path / "b", "")
    assert main(["sim", str(tmp_path / "a"), str(tmp_path / "b"), "--no-browser"]) == 1
    assert "test.demo" in capsys.readouterr().err


class Sim:
    """`shuffy sim` as a person starts it."""

    def __init__(self, tmp_path, *folders):
        self.port = free_port()
        if signal.getsignal(signal.SIGINT) == signal.SIG_IGN:   # tests started with & ignore Ctrl+C, and so would this
            signal.signal(signal.SIGINT, signal.default_int_handler)
        self.process = subprocess.Popen(
            [sys.executable, "-m", "shuffy.cli", "sim", *map(str, folders), "--no-browser", "--port", str(self.port)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env={**os.environ, "HOME": str(tmp_path / "home")})
        self.lines = []
        threading.Thread(target=lambda: self.lines.extend(iter(self.process.stdout.readline, "")), daemon=True).start()
        self.wait_for("http://")
        address = next(l for l in self.lines if "http://" in l)     # another program may have taken the port meanwhile
        self.port = int(re.search(r":(\d+)/", address).group(1))

    def wait_for(self, text, seconds=8):
        end = time.monotonic() + seconds
        while not any(text in l for l in self.lines):
            assert time.monotonic() < end and self.process.poll() is None, "".join(self.lines)
            time.sleep(0.02)

    def press(self, name):
        assert request(self, "POST", "/input", json.dumps({"name": name}))[0] == 204

    def stop(self):
        self.process.send_signal(signal.SIGINT)
        try:
            return self.process.wait(5)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            raise


APP = """
from shuffy import App
app = App()
print("version one, pid", __import__("os").getpid())
@app.on_select
def select(): print("selected")
@app.on_draw
def draw(screen): screen.text(0, 0, "hi")
app.run()
"""


def test_sim_runs_an_app_in_a_folder_with_spaces(tmp_path):
    folder = tmp_path / "my nice app"
    write_app(folder, APP)
    sim = Sim(tmp_path, folder)
    try:
        sim.wait_for("version one")
        end = time.monotonic() + 5
        while not any("selected" in l for l in sim.lines) and time.monotonic() < end:
            sim.press("select")
            time.sleep(0.1)
        sim.wait_for("selected")
    finally:
        assert sim.stop() == 0
    assert "Traceback" not in "".join(sim.lines)
    pid = int(next(l for l in sim.lines if "pid" in l).split()[-1])
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_edit_restarts_the_app_even_after_a_mistake(tmp_path):
    write_app(tmp_path / "app", APP)
    main_py = Path(tmp_path / "app" / "main.py")
    sim = Sim(tmp_path, tmp_path / "app")
    try:
        sim.wait_for("version one")
        main_py.write_text("def broken(:")
        sim.wait_for("SyntaxError")
        main_py.write_text(APP.replace("one", "two"))
        sim.wait_for("version two")
        (tmp_path / "app" / "shuffy.toml").write_text("oops")
        sim.wait_for("shuffy.toml cannot be read")
        assert sim.process.poll() is None
    finally:
        assert sim.stop() == 0


def test_power_ends_the_simulator(tmp_path):
    write_app(tmp_path / "app", APP)
    sim = Sim(tmp_path, tmp_path / "app")
    sim.wait_for("version one")
    sim.press("power_off")
    assert sim.process.wait(5) == 0


def test_ctrl_c_lets_the_app_save(tmp_path):
    main(["new", str(tmp_path / "x")])
    sim = Sim(tmp_path, tmp_path / "x")
    e = Events(sim.port)
    loading = e.frame()
    while (drawn := e.frame()) == loading:
        pass
    sim.press("move")
    while e.frame() == drawn:
        pass
    e.close()
    assert sim.stop() == 0
    assert (tmp_path / "home" / ".cache" / "shuffy-sim" / "com.example.x" / "count.json").read_text() == "1"
    assert "gone" not in "".join(sim.lines)


def test_app_that_writes_into_its_own_folder_is_not_restarted(tmp_path):
    write_app(tmp_path / "app", "import time\nopen('log.txt', 'a').write(str(time.time()))\nopen('out.json', 'a').write('1')\n" + APP)
    sim = Sim(tmp_path, tmp_path / "app")
    sim.wait_for("version one")
    time.sleep(2.5)
    assert sim.stop() == 0
    assert "".join(sim.lines).count("version one") == 1


# -- the knob ------------------------------------------------------------------------------------

def test_knob_over_http(server):
    for body in ('{"pressed": true}', '{"pressed": false}', '{"steps": -3}'):
        assert request(server, "POST", "/knob", body)[0] == 204
    assert server.knob_seen == [("pressed", True), ("pressed", False), ("steps", -3)]


@pytest.mark.parametrize("body", ['{"steps": 1000}', '{"steps": true}', '{"steps": 1.5}', '{"pressed": "yes"}', '{"pressed": 1}',
                                  '{"pressed": true, "steps": 1}', '{}', '[]', 'nonsense', ''])
def test_bad_knob_input_is_refused(server, body):
    assert request(server, "POST", "/knob", body)[0] == 400 and server.knob_seen == []


def test_other_sites_cannot_press_the_knob(server):
    assert request(server, "POST", "/knob", '{"pressed": true}', Origin="https://example.com")[0] == 403
    assert server.knob_seen == []


def test_closed_page_releases_the_knob(server):
    first, second = Events(server.port), Events(server.port)
    first.frame(), second.frame()
    first.close()
    time.sleep(2.5)
    assert server.knob_seen == []                   # another page is still open
    second.close()
    end = time.monotonic() + 4
    while server.knob_seen != [("pressed", False)]:
        assert time.monotonic() < end
        time.sleep(0.05)


KNOB_APP = """
from shuffy import App
app = App()
@app.on_draw
def draw(screen): print("drawn")
@app.on_select
def select(): print("selected")
@app.on_move
def move(steps): print("moved", steps)
@app.on_back
def back():
    print("back")
    return True
app.run()
"""


def test_the_real_knob_works_in_the_simulator(tmp_path):
    write_app(tmp_path / "app", KNOB_APP)
    sim = Sim(tmp_path, tmp_path / "app")
    knob = lambda **what: request(sim, "POST", "/knob", json.dumps(what))
    try:
        sim.wait_for("drawn")
        knob(steps=2)
        sim.wait_for("moved 2")
        knob(pressed=True), knob(pressed=False)
        sim.wait_for("selected")
        knob(pressed=True)
        time.sleep(0.4)
        assert not any("back" in l for l in sim.lines)
        sim.wait_for("back")                        # while it is still held
        knob(pressed=False)
        time.sleep(0.2)
        assert sum("selected" in l for l in sim.lines) == 1
    finally:
        assert sim.stop() == 0


# -- shuffy's own apps ---------------------------------------------------------------------------

ASKS = """
from shuffy import App
app = App()
print("%s is here")
app.request("system.about", done=lambda a: print("allowed"), failed=lambda e: print("refused:", e))
@app.on_draw
def draw(screen): screen.text(0, 0, "hi")
app.run()
"""


def test_an_id_does_not_make_an_app_our_own(tmp_path):
    write_app(tmp_path / "app", ASKS % "fake", app_id="shuffy.settings")
    sim = Sim(tmp_path, tmp_path / "app")
    try:
        sim.wait_for("refused:")
    finally:
        assert sim.stop() == 0
    assert not any("allowed" in l for l in sim.lines)


def test_the_folder_does(tmp_path, monkeypatch):
    import shuffy.sim as sim
    monkeypatch.setattr(sim, "APPS", tmp_path / "apps")
    ours, other = write_app(tmp_path / "apps" / "a", ""), write_app(tmp_path / "b", "")
    assert sim.is_own(ours) and not sim.is_own(other)


def test_start_app_opens_after_boot(tmp_path):
    from shuffy.core.settings import Settings
    for name in ("one", "two"):
        write_app(tmp_path / name, ASKS % name, name=name, app_id=f"test.{name}")
    settings = Settings(tmp_path / "home" / ".cache" / "shuffy-sim" / "device")
    settings.start_app = "test.two"
    sim = Sim(tmp_path, tmp_path / "one", tmp_path / "two")
    try:
        sim.wait_for("two is here")
    finally:
        assert sim.stop() == 0
    settings.start_app = None
    sim = Sim(tmp_path, tmp_path / "one", tmp_path / "two")
    time.sleep(2.2)
    assert sim.stop() == 0 and not any("is here" in l for l in sim.lines)


def test_sim_without_a_folder_opens_our_apps(tmp_path, monkeypatch):
    import shuffy.sim
    seen = []
    monkeypatch.setattr(shuffy.sim, "simulate", lambda apps, port, browser, installed: seen.append([a.id for a in apps]) or 0)
    assert main(["sim"]) == 0 and "shuffy.breakout" in seen[0]
    monkeypatch.setattr(shuffy.sim, "APPS", tmp_path / "nothing")
    assert main(["sim"]) == 1 and len(seen) == 1


# -- installing while the simulator runs ---------------------------------------------------
@pytest.fixture
def root(monkeypatch):
    folder = Path(tempfile.mkdtemp(prefix="shf", dir="/tmp"))       # short, because of the socket
    monkeypatch.setenv("SHUFFY_ROOT", str(folder))
    yield folder
    shutil.rmtree(folder)


def shuffy(tmp_path, *line):
    return subprocess.run([sys.executable, "-m", "shuffy.cli", *map(str, line)], capture_output=True, text=True, timeout=30,
                          stdin=subprocess.DEVNULL, env={**os.environ, "HOME": str(tmp_path / "home")})


SNAKE = """
from shuffy import App
app = App()
print("snake {version} is open", flush=True)
@app.on_close
def close(): app.data.save("score", 7)
@app.on_draw
def draw(screen): screen.text(0, 0, "snake")
app.run()
"""


def snake(tmp_path, version):
    folder = tmp_path / f"snake-{version}"
    write_app(folder, SNAKE.replace("{version}", version), name="Snake", app_id="test.snake")
    toml = folder / "shuffy.toml"
    toml.write_text(toml.read_text().replace("1.0.0", version))
    return folder


def test_install_while_the_simulator_runs(tmp_path, root):
    save = tmp_path / "home" / ".cache" / "shuffy-sim" / "test.snake"
    sim = Sim(tmp_path)                     # shuffy's own apps, and the installed ones
    try:
        assert f"{OURS} apps" in shuffy(tmp_path, "status").stdout
        assert shuffy(tmp_path, "run", "snake").returncode == 1
        r = shuffy(tmp_path, "install", snake(tmp_path, "1.0.0"), "--yes")
        assert r.returncode == 0 and r.stderr == ""
        assert f"{OURS + 1} apps" in shuffy(tmp_path, "status").stdout
        assert shuffy(tmp_path, "run", "snake").returncode == 0
        sim.wait_for("snake 1.0.0 is open")
        assert "Snake is open" in shuffy(tmp_path, "status").stdout
        assert "snake 1.0.0 is open" in shuffy(tmp_path, "logs").stdout
        shuffy(tmp_path, "install", snake(tmp_path, "2.0.0"), "--yes")
        assert any(save.iterdir())          # it was open, and could save before the new version came
        shuffy(tmp_path, "run", "snake")
        sim.wait_for("snake 2.0.0 is open")
        assert shuffy(tmp_path, "remove", "snake", "--yes", "--delete-data").returncode == 0
        assert not save.exists() and f"{OURS} apps" in shuffy(tmp_path, "status").stdout
    finally:
        assert sim.stop() == 0
    assert not (root / "command.sock").exists() and "Traceback" not in "".join(sim.lines)
    assert len(list((root / "store").iterdir())) <= 1


def test_named_apps_only(tmp_path, root):
    shuffy(tmp_path, "install", snake(tmp_path, "1.0.0"), "--yes")
    sim = Sim(tmp_path, snake(tmp_path, "3.0.0"))
    try:
        sim.wait_for("snake 3.0.0 is open")
        assert "1 app" in shuffy(tmp_path, "status").stdout
        shuffy(tmp_path, "install", snake(tmp_path, "2.0.0"), "--yes")
        assert "Snake is open" in shuffy(tmp_path, "status").stdout
    finally:
        assert sim.stop() == 0


def test_no_shuffy_running(tmp_path, root):
    assert shuffy(tmp_path, "install", snake(tmp_path, "1.0.0"), "--yes").returncode == 0
    for line in (["status"], ["logs"], ["run", "snake"]):
        r = shuffy(tmp_path, *line)
        assert r.returncode == 1 and "not running" in r.stdout + r.stderr


def test_two_simulators(tmp_path, root):
    write_app(tmp_path / "app", APP)
    first = Sim(tmp_path)
    try:
        second = Sim(tmp_path, tmp_path / "app")
        try:
            second.wait_for("already")
            second.wait_for("version one")
        finally:
            assert second.stop() == 0
        assert f"{OURS} apps" in shuffy(tmp_path, "status").stdout
    finally:
        assert first.stop() == 0


def test_path_that_is_too_long_for_a_socket(tmp_path, monkeypatch):
    monkeypatch.setenv("SHUFFY_ROOT", str(tmp_path / ("x" * 100)))
    write_app(tmp_path / "app", APP)
    sim = Sim(tmp_path, tmp_path / "app")
    try:
        sim.wait_for("cannot reach")
        sim.wait_for("version one")
    finally:
        assert sim.stop() == 0
