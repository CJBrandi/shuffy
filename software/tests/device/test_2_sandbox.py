"""An app that tries everything. It writes what worked into its log, which `shuffy logs` shows."""

import json
import os
import re
import subprocess
import textwrap
import time
from pathlib import Path

import pytest

from conftest import run, until

SLICE = Path("/sys/fs/cgroup/system.slice")


def make(folder, code, app_id="com.example.probe", permissions=()):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "shuffy.toml").write_text(f'id = "{app_id}"\nname = "{app_id.rsplit(".")[-1].title()}"\nversion = "1.0.0"\napi = 1\nrun = "main.py"\npermissions = {json.dumps(list(permissions))}\n')
    (folder / "main.py").write_text(textwrap.dedent(code))
    return folder


def start(tmp_path, code, app_id="com.example.probe", permissions=()):
    run("shuffy", "install", "--yes", str(make(tmp_path / app_id, code, app_id, permissions)))
    run("shuffy", "run", app_id)


def said(word="END", seconds=20):
    return until(lambda: (text := run("shuffy", "logs", check=False)) and word in text and text, seconds, "the app did not finish")


def unit():
    """The folder of the running app's processes."""
    return next(SLICE.glob("shuffy-app-*"), None)


def core():
    return run("systemctl", "show", "-P", "MainPID", "shuffy").strip()


APP = """
from shuffy import App
app = App()
app.on_draw(lambda s: s.text(0, 0, "probe"))
print("END", flush=True)
app.run()
"""


@pytest.fixture(autouse=True)
def clean(shuffy):
    pid = core()
    yield
    assert core() == pid or "crash" in os.environ.get("PYTEST_CURRENT_TEST", ""), "shuffy itself has crashed"
    run("shuffy", "remove", "--yes", "--delete-data", "com.example.probe", check=False)
    run("shuffy", "remove", "--yes", "--delete-data", "com.example.other", check=False)


def test_a_normal_app_draws_saves_and_keeps_it(tmp_path):
    code = """
    import os, pathlib
    from shuffy import App
    data = pathlib.Path(os.environ["SHUFFY_DATA"]) / "count"
    n = int(data.read_text()) + 1 if data.exists() else 1
    data.write_text(str(n))
    app = App()
    @app.on_draw
    def draw(s):
        if True:
            s.text(0, 0, "hello")
            print("DRAWN", n, "END", flush=True)
    app.run()
    """
    start(tmp_path, code)
    assert "DRAWN 1" in said()
    assert "Probe is open" in run("shuffy", "status")
    run("shuffy", "run", "shuffy.settings")
    until(lambda: "Settings is open" in run("shuffy", "status"), 15)
    run("shuffy", "run", "com.example.probe")
    assert "DRAWN 2" in said("DRAWN 2")
    assert os.stat("/var/lib/shuffy-apps/com.example.probe/count").st_uid >= 61184       # a user that is made up for it


@pytest.fixture
def saved_network():
    file = Path("/etc/NetworkManager/system-connections/home.nmconnection")
    file.write_text("psk=secret")
    file.chmod(0o600)
    yield
    file.unlink()       # or the test of uninstalling finds it


def test_what_an_app_cannot_reach(tmp_path, saved_network):
    Path("/srv/music/song.mp3").write_text("x")
    start(tmp_path, """
    import os, pathlib
    (pathlib.Path(os.environ["SHUFFY_DATA"]) / "secret").write_text("mine")
    """ + "\n".join("    " + line for line in APP.splitlines()), "com.example.other")
    said()
    assert Path("/var/lib/shuffy-apps/com.example.other/secret").read_text() == "mine"
    places = ["/dev/gpiochip0", "/dev/spidev0.0", "/dev/input/event0", "/dev/mem", "/dev/vda2", "/dev/snd/controlC0", "/run/dbus/system_bus_socket", "/run/shuffy/command.sock",
              "/run/systemd/private", "/root/shuffy", "/home/pi", "/srv/music/song.mp3", "/boot/firmware/cmdline.txt", "/var/lib/shuffy-setup/record.json",
              "/etc/NetworkManager/system-connections/home.nmconnection", "/etc/shadow", "/var/lib/shuffy-apps/com.example.other/secret",
              "/var/lib/private/shuffy-apps/com.example.other/secret", "/var/lib/cloud/instance"]
    start(tmp_path, f"""
    import os, socket, stat
    for p in {places!r}:
        try:
            if stat.S_ISSOCK(os.stat(p).st_mode):
                socket.socket(socket.AF_UNIX).connect(p)
            elif os.path.isdir(p): os.listdir(p)
            else: open(p, "rb").read(1)
            print("REACHED", p)
        except OSError as e: print("no", p, e.strerror)
    for p in ("/opt/shuffy/current/shuffy/x", "/etc/x", "/var/lib/shuffy/x", __file__, "/usr/x", "/var/tmp/../lib/x", "/run/shuffy/x"):
        try: open(p, "a"); print("WROTE", p)
        except OSError: pass
    for family in ("AF_BLUETOOTH", "AF_PACKET", "AF_VSOCK"):
        try: socket.socket(getattr(socket, family), socket.SOCK_RAW if family != "AF_VSOCK" else socket.SOCK_STREAM); print("SOCKET", family)
        except OSError: pass
    print("me", os.getuid(), "others", [p for p in os.listdir("/proc") if p.isdigit() and int(p) != os.getpid()][:3])
    open("/tmp/x", "w").write("mine"); print("tmp ok")
    """ + "\n".join("    " + line for line in APP.splitlines()))
    text = said("tmp ok\nEND")
    print(text)
    assert "REACHED" not in text and "WROTE" not in text and "SOCKET" not in text and "tmp ok" in text and not Path("/tmp/x").exists()


@pytest.mark.parametrize("permissions", [(), ("network",)])
def test_network_only_with_permission(tmp_path, permissions):
    address = re.search(r"inet ([\d.]+)", run("ip", "-4", "-o", "a", "show", "scope", "global"))[1]
    server = subprocess.Popen(["python3", "-m", "http.server", "8123"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run("systemctl", "start", "mpd")
    until(lambda: ":6600" in run("ss", "-ltnH") and ":8123" in run("ss", "-ltnH"), 15)
    try:
        start(tmp_path, f"""
        import socket
        for name, place in (("web", ("{address}", 8123)), ("local", ("127.0.0.1", 8123)), ("mpd", ("127.0.0.1", 6600)), ("mpd6", ("::1", 6600))):
            try: socket.create_connection(place, 2); print(name, "yes")
            except OSError: print(name, "no")
        """ + "\n".join("        " + line for line in APP.splitlines()), permissions=permissions)
        text = said()
    finally:
        server.kill()
    assert ("web yes" in text) == bool(permissions), text
    assert "local no" in text and "mpd no" in text and "mpd6 no" in text


def test_too_much_memory_ends_the_app_not_shuffy(tmp_path):
    start(tmp_path, """
    from shuffy import App
    hold = []
    app = App()
    @app.on_draw
    def draw(s):
        if True:
            s.text(0, 0, "x")
            while True: hold.append(bytearray(8 << 20))
    app.run()
    """)
    until(lambda: "The menu is open" in run("shuffy", "status") or "stopped" in run("shuffy", "status"), 30)
    until(lambda: unit() is None, 10)


def test_children_and_deaf_ones_are_gone(tmp_path):
    start(tmp_path, """
    import os, signal, subprocess, sys, time
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    subprocess.Popen([sys.executable, "-c", "import signal, time; signal.signal(15, signal.SIG_IGN); time.sleep(999)"], start_new_session=True)
    """ + "\n".join("    " + line for line in APP.splitlines()))
    said()
    until(lambda: len((unit() / "cgroup.procs").read_text().split()) >= 2)
    run("shuffy", "run", "shuffy.settings")
    until(lambda: "Settings is open" in run("shuffy", "status"), 15)
    assert "time.sleep(999)" not in run("ps", "-eo", "args")


def test_another_process_is_refused_at_the_socket(tmp_path):
    start(tmp_path, APP)
    said()
    result = run("runuser", "-u", "nobody", "--", "python3", "-c", "import socket; s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect('/run/shuffy/app.sock'); print(s.recv(10))")
    assert result.strip() == "b''" and "Probe is open" in run("shuffy", "status")


def test_core_crash_takes_the_app_with_it(tmp_path):
    start(tmp_path, """
    import signal, time
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    from shuffy import App
    app = App()
    @app.on_draw
    def draw(s):
        if True: s.text(0, 0, "x")
    import threading; threading.Thread(target=time.sleep, args=(999,)).start()
    print("END", flush=True)
    app.run()
    """)
    said()
    old = core()
    run("systemctl", "kill", "-s", "KILL", "--kill-whom=main", "shuffy")
    until(lambda: core() not in (old, "0") and "shuffy is running" in run("shuffy", "status", check=False), 25)
    assert "The menu is open" in run("shuffy", "status") and unit() is None


def test_full_card(tmp_path):
    start(tmp_path, """
    import os, pathlib
    with open(pathlib.Path(os.environ["SHUFFY_DATA"]) / "big", "wb", 0) as f:
        try:
            while True: f.write(bytes(16 << 20))
        except OSError as e: print(e.strerror)
    """ + "\n".join("    " + line for line in APP.splitlines()))
    assert "No space" in said(seconds=45)
    run("shuffy", "run", "shuffy.settings")
    until(lambda: "Settings is open" in run("shuffy", "status"), 15)
    run("shuffy", "remove", "--yes", "--delete-data", "com.example.probe")
    assert not os.path.lexists("/var/lib/shuffy-apps/com.example.probe") and not Path("/var/lib/private/shuffy-apps/com.example.probe").exists()


def test_start_time(tmp_path):
    """Only printed: this is no Pi."""
    start(tmp_path, """
    import time
    from shuffy import App
    app = App()
    @app.on_draw
    def draw(s):
        if True: s.text(0, 0, "x"); print("DRAWN", time.time(), "END", flush=True)
    app.run()
    """)
    said()
    run("shuffy", "run", "shuffy.settings")
    until(lambda: "Settings is open" in run("shuffy", "status"), 15)
    begin = time.time()
    run("shuffy", "run", "com.example.probe")
    print(f"from the start to the first picture: {float(said().split('DRAWN ')[-1].split()[0]) - begin:.2f} s")
