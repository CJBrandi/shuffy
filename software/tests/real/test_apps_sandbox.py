"""A real app, locked in by systemd as on the device: sounds, the shared folder and the file picker."""

import http.client
import os
import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest
from conftest import run
from sound import loudest

from shuffy.core import sandbox
from shuffy.core.controls import Input
from shuffy.core.core import Core
from shuffy.files import Files
from shuffy.manifest import load_manifest
from shuffy.services.sound import SoundService
from shuffy.services.volume import VolumeService

PLACE = Path("/opt/shuffy-test")        # not below /root or /home: those are hidden from apps

APP = """
import math, array, os
from shuffy import App, FilesError
app = App()

def look():
    for path in ("/dev/snd/controlC0", "/dev/snd/pcmC0D0p"):
        try: open(path, "rb"); print("REACHED", path)
        except OSError: pass
    try:
        with app.files.open("music/from-app.txt", "w") as f:
            f.write("saved by the app")
        print("saved", [e.name for e in app.files.list("music")])
    except FilesError as exc:
        print("files:", exc)

def got(file):
    print("picked", file.read())

@app.on("go")
def go(value):
    look()
    square = array.array("h", [32767 if i % 48 < 24 else -32767 for i in range(48000)]).tobytes()
    app.sound.samples(square * 6, 48000, failed=print)
    print("playing")

@app.on("pick")
def pick(value):
    app.pick_file(".txt", got)

app.on_draw(lambda screen: screen.text(0, 0, "probe"))
app.run()
"""


class Controls:
    multi = False

    def __init__(self):
        self.waiting = []

    def filenos(self):
        return []

    def poll(self, now):
        out, self.waiting = self.waiting, []
        return out

    def next_wakeup(self, now):
        return None

    def held(self, now):
        return 0.0


@pytest.fixture
def shared():
    run("groupadd", "-f", "--system", "shuffy-files")
    folder = Path("/srv/shuffy")
    shutil.rmtree(folder, ignore_errors=True)
    Path("/srv/music").mkdir(parents=True, exist_ok=True)
    folder.mkdir(parents=True)
    for place in (folder, Path("/srv/music")):
        shutil.chown(place, group="shuffy-files")
        place.chmod(0o2775)
    os.symlink("/srv/music", folder / "music")
    (folder / "read me.txt").write_text("for every app")
    (folder / "read me.txt").chmod(0o644)
    yield folder
    Path("/srv/music/from-app.txt").unlink(missing_ok=True)
    shutil.rmtree(folder)


@pytest.mark.parametrize("permissions", [["sound", "files-write"], ["sound", "files"], []])
def test_a_locked_in_app(card, shared, monkeypatch, permissions):
    shutil.rmtree(PLACE, ignore_errors=True)
    shutil.copytree(Path(__file__).parents[2] / "shuffy", PLACE / "shuffy")
    (PLACE / "app").mkdir()
    (PLACE / "app" / "main.py").write_text(APP)
    (PLACE / "app" / "shuffy.toml").write_text(
        f'id = "test.probe"\nname = "Probe"\nversion = "1.0.0"\napi = 1\nrun = "main.py"\npermissions = {permissions}\n')
    run("chmod", "-R", "a+rX", str(PLACE))
    monkeypatch.setattr(sandbox, "PACKAGE_ROOT", str(PLACE))
    folder = Path(tempfile.mkdtemp(prefix="shf", dir="/run"))
    folder.chmod(0o755)
    controls, lines = Controls(), []
    runner = sandbox.SandboxRunner(on_line=lines.append)
    runner.files = shared
    volume = VolumeService()
    core = Core(show=lambda frame: None, controls=controls, runner=runner, apps=[load_manifest(PLACE / "app")],
                socket_path=folder / "app.sock", poweroff=lambda: None, splash_s=0, services=[volume, SoundService(volume)])
    (folder / "app.sock").chmod(0o666)

    def until(condition, seconds=15.0):
        end = time.monotonic() + seconds
        while not condition():
            assert time.monotonic() < end, "\n".join(lines)
            core.step(0.02)

    try:
        core.launch("test.probe")
        until(lambda: core._greeted)
        controls.waiting = [Input("go", 1)]
        until(lambda: "playing" in lines)
        heard: list = []
        listener = threading.Thread(target=lambda: (time.sleep(1.0), heard.append(loudest(0.3))), daemon=True)
        listener.start()
        until(lambda: heard)
        assert not any(line.startswith("REACHED") for line in lines), lines
        if "sound" in permissions:
            assert -46 < heard[0] < -42, (heard, lines)      # 30 %, and the way of apps is 12 dB below the limit
        else:
            assert heard[0] is None and "This app needs the permission sound" in lines
        controls.waiting = [Input("pick", 1)]
        until(lambda: core._pick is not None)
        rows = [name for name, _ in core._pick[1]._rows]
        controls.waiting = [Input("move", rows.index("read me.txt")), Input("select", 1)]
        until(lambda: "picked b'for every app'" in lines)
        if "files-write" in permissions:
            assert any(line.startswith("saved ") and "'from-app.txt'" in line for line in lines), lines
            saved = Path("/srv/music/from-app.txt")
            assert saved.read_text() == "saved by the app" and saved.stat().st_mode & 0o664 == 0o664
            assert saved.group() == "shuffy-files"
            run("runuser", "-u", "nobody", "--", "cat", str(saved))        # MPD and SSH can read it
        else:
            word = "permission files-write" if "files" in permissions else "permission files"
            assert any(line.startswith("files:") and line.endswith(word) for line in lines), lines
    finally:
        core.close()
        shutil.rmtree(PLACE, ignore_errors=True)
        shutil.rmtree(folder, ignore_errors=True)


DROP = """
import runpy, secrets, sys
sys.path.insert(0, "{app}")
import receive
secrets.randbelow = lambda n: 123456
start = receive.Receiver.start
def told(self, *args):
    start(self, *args)
    print("port", self.port)
receive.Receiver.start = told
runpy.run_path("{app}/main.py", run_name="__main__")
"""


def test_drop_locked_in(shared, monkeypatch):
    """The real Drop app in its real cage: a phone in the network sends a song, and MPD can read it."""
    shutil.rmtree(PLACE, ignore_errors=True)
    software = Path(__file__).parents[2]
    shutil.copytree(software / "shuffy", PLACE / "shuffy")
    shutil.copytree(software / "apps" / "drop", PLACE / "app")
    (PLACE / "app" / "run.py").write_text(DROP.format(app=PLACE / "app"))
    toml = PLACE / "app" / "shuffy.toml"
    toml.write_text(toml.read_text().replace('run = "main.py"', 'run = "run.py"'))
    run("chmod", "-R", "a+rX", str(PLACE))
    monkeypatch.setattr(sandbox, "PACKAGE_ROOT", str(PLACE))
    run("ip", "address", "replace", "10.55.0.1/24", "dev", "lo")       # not 127.0.0.1: apps are kept from that
    folder = Path(tempfile.mkdtemp(prefix="shf", dir="/run"))
    folder.chmod(0o755)
    lines: list[str] = []
    runner = sandbox.SandboxRunner(on_line=lines.append)
    core = Core(show=lambda frame: None, controls=Controls(), runner=runner, apps=[load_manifest(PLACE / "app")],
                socket_path=folder / "app.sock", poweroff=lambda: None, splash_s=0, services=[])
    (folder / "app.sock").chmod(0o666)
    saved = Path("/srv/music/From a phone.mp3")
    try:
        core.launch("shuffy.drop")
        end = time.monotonic() + 15
        while not any(line.startswith("port ") for line in lines):
            assert time.monotonic() < end, "\n".join(lines)
            core.step(0.02)
        port = int(next(line for line in lines if line.startswith("port ")).split()[1])
        host = f"{socket.gethostname().split('.')[0].lower()}.local:{port}"
        song = os.urandom(3_000_000)
        for code, status in (("000000", 401), ("123456", 200)):
            phone = http.client.HTTPConnection("10.55.0.1", port, timeout=10)
            phone.request("POST", "/upload?name=From%20a%20phone.mp3", song, {"Host": host, "X-Shuffy-Code": code})
            assert phone.getresponse().status == status, lines
            phone.close()
        assert saved.read_bytes() == song and saved.group() == "shuffy-files"
        run("runuser", "-u", "nobody", "--", "test", "-r", str(saved))
    finally:
        core.close()
        saved.unlink(missing_ok=True)
        run("ip", "address", "del", "10.55.0.1/24", "dev", "lo")
        shutil.rmtree(PLACE, ignore_errors=True)
        shutil.rmtree(folder, ignore_errors=True)
