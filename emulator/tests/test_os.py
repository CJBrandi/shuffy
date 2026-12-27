"""Shuffy OS on the emulated hardware, and the choice between it and today's player."""

import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from shuffy_emulator import cli, client, firmware, paths, reader
from test_device import SOFTWARE, emu, log, until  # noqa: F401

# the branch of this repository may not have it yet: SHUFFY_OS names another software/ folder
OS = Path(os.environ.get("SHUFFY_OS") or SOFTWARE)
needs_os = pytest.mark.skipif(not (OS / "shuffy/core/__main__.py").is_file(), reason="this software/ has no Shuffy OS yet")


@pytest.mark.parametrize("named", ["shuffy.app", "shuffy.core"])
def test_choice(emu, tmp_path, named):
    """Shuffy OS starts, whichever of the two shuffy.service names. The log says when that is not the one."""
    folder = tmp_path / "both"
    shutil.copytree(SOFTWARE, folder, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    for name, says in (("core/__main__.py", "I am the os"), ("app.py", "I am the player")):
        (folder / "shuffy" / name).parent.mkdir(exist_ok=True)
        (folder / "shuffy" / name).write_text(f"import os, time; print({says!r}, os.path.exists(os.environ['SHUFFY_EMU_CARD'] + '/etc/shuffy-device'), flush=True); time.sleep(600)")
    (folder / "shuffy/core/__init__.py").touch()
    unit = folder / firmware.UNIT
    unit.write_text(re.sub(r"-m shuffy\.\w+", f"-m {named}", unit.read_text()))
    emu.ask("load", source=str(folder))
    emu.ask("on")
    until(lambda: "I am the os True" in log(emu))
    assert emu.ask("status")["choice"] and ("On a real shuffy" in log(emu)) == (named == "shuffy.app")
    emu.ask("boot", player=True)
    until(lambda: "I am the player" in log(emu))
    emu.ask("boot", player=False)
    until(lambda: log(emu).count("I am the os") == 2)


# -- the real one -------------------------------------------------------------------
def text(c):
    return "\n".join(reader.read(c.picture()[1]))


def press(c, seconds):
    c.ask("knob", pressed=True)
    time.sleep(seconds)
    c.ask("knob", pressed=False)


def click(c, times) -> float:
    """Click quickly. Returns the longest pause there may have been: a busy computer makes the finger slow."""
    longest, up = 0.0, None
    for _ in range(times):
        c.ask("knob", pressed=True)
        if up is not None:
            longest = max(longest, time.monotonic() - up)
        time.sleep(0.08)
        up = time.monotonic()       # before it is let go: rather too long than too short
        c.ask("knob", pressed=False)
        time.sleep(0.08)
    return longest


def app(folder, name, code):
    place = folder / "apps" / name.lower()
    place.mkdir(parents=True)
    (place / "shuffy.toml").write_text(f'id = "test.{name.lower()}"\nname = "{name}"\nversion = "1.0.0"\napi = 1\nrun = "main.py"\n')
    (place / "main.py").write_text("import time\nfrom shuffy import App\napp = App()\n" + code + "\napp.run()\n")


CLICKS = """
seen, moved = [], [0]
app.on_select(lambda: seen.append("one")); app.on_double(lambda: seen.append("two")); app.on_triple(lambda: seen.append("three"))
@app.on_move
def move(steps): moved[0] += steps
@app.on_draw
def draw(s):
    s.text(0, 0, f"seen {len(seen)} {seen[-1] if seen else ''}"); s.text(0, 20, f"moved {moved[0]}")
"""
FREEZE = """
app.on_select(lambda: time.sleep(600)); app.on_draw(lambda s: s.text(0, 0, "ready"))
"""


@pytest.fixture
def shuffy(emu, tmp_path):
    folder = tmp_path / "os"
    shutil.copytree(OS, folder, ignore=shutil.ignore_patterns("__pycache__", ".venv", "tests", "apps", "*.egg-info"))
    app(folder, "Aclicks", CLICKS)
    app(folder, "Bfreeze", FREEZE)
    emu.ask("load", source=str(folder))
    return emu


def off(c):
    until(lambda: c.ask("status")["state"] == "off")
    said = log(c)
    assert "--- poweroff asked for" in said and "WARNING" not in said and "Traceback" not in said, said


@needs_os
def test_clicks_turns_and_home(shuffy):
    shuffy.ask("on")
    until(lambda: "Aclicks" in text(shuffy))
    press(shuffy, 0.15)
    until(lambda: "moved 0" in text(shuffy))
    shuffy.ask("turn", steps=7)
    until(lambda: "moved 7" in text(shuffy))
    for times, name in enumerate(("one", "two", "three"), 1):       # the switch chatters at each of them
        # Clicks with pauses near the limit of 0.3 s were no double click, so they prove nothing. And a shuffy on a
        # busy computer may miss one of quick clicks, but not each time.
        wrong = []
        for _ in range(10):
            before = int(re.search(r"seen (\d+)", text(shuffy))[1])
            pause = click(shuffy, times)
            time.sleep(1.5)
            if pause < 0.2:
                if f"seen {before + 1} {name}" in text(shuffy):
                    break
                wrong.append(text(shuffy))
                assert len(wrong) < 3, f"{times} clicks: {wrong}"
        else:
            pytest.skip("this computer is too busy to click quickly")
    press(shuffy, 3.3)
    until(lambda: "Aclicks" in text(shuffy) and "moved" not in text(shuffy))


@needs_os
def test_switch_on_hold_then_power_tile(shuffy):
    """The press that switches on does nothing, however long. Letting go early on Power does nothing either."""
    shuffy.ask("knob", pressed=True)
    until(lambda: "Aclicks" in text(shuffy))
    time.sleep(9)
    shuffy.ask("knob", pressed=False)
    time.sleep(0.5)
    assert "Aclicks" in text(shuffy) and shuffy.ask("status")["state"] == "running"
    shuffy.ask("turn", steps=2)
    until(lambda: "Power" in text(shuffy))
    press(shuffy, 1.5)
    time.sleep(0.5)
    assert "Power" in text(shuffy) and shuffy.ask("status")["state"] == "running"
    shuffy.ask("knob", pressed=True)
    until(lambda: shuffy.ask("status")["state"] == "halted")
    assert "Powering off" in text(shuffy)       # stays on the screen, and the held knob still powers it
    shuffy.ask("knob", pressed=False)
    off(shuffy)


@needs_os
def test_a_frozen_app_can_be_switched_off(shuffy):
    shuffy.ask("on")
    until(lambda: "Aclicks" in text(shuffy))
    shuffy.ask("turn", steps=1)
    until(lambda: "Bfreeze" in text(shuffy))
    press(shuffy, 0.15)
    until(lambda: "ready" in text(shuffy))
    press(shuffy, 0.15)
    time.sleep(0.5)
    press(shuffy, 4.5)      # the countdown starts at 3 s; letting go brings the menu back
    until(lambda: "Bfreeze" in text(shuffy))
    assert shuffy.ask("status")["state"] == "running"
    press(shuffy, 11)
    off(shuffy)


@needs_os
def test_a_crash_starts_it_again(shuffy):
    shuffy.ask("on")
    until(lambda: "Aclicks" in text(shuffy))
    if sys.platform == "win32":
        pytest.skip("no kill there")
    found = subprocess.run(["pgrep", "-f", "start.py shuffy.core"], capture_output=True, text=True).stdout.split()
    ours = [int(p) for p in found if str(paths.HOME) in subprocess.run(["lsof", "-a", "-p", p, "-d", "cwd", "-Fn"], capture_output=True, text=True).stdout]
    assert len(ours) == 1
    os.kill(ours[0], signal.SIGKILL)
    until(lambda: shuffy.ask("status")["starts"] == 2 and "Aclicks" in text(shuffy))
    assert shuffy.ask("status")["latch"]        # and the power stayed on


def typed(capfd, *words):
    """`emu shuffy ...`: exit code, and what it said."""
    code = cli.run(["shuffy", *words])
    out, err = capfd.readouterr()
    return code, (out + err).replace("\r\n", "\n")       # Windows ends its lines that way


@needs_os
def test_the_shuffy_command(shuffy, tmp_path, capfd):
    with pytest.raises(client.EmulatorError, match="off"):
        cli.run(["shuffy", "list"])
    shuffy.ask("on")
    until(lambda: "Aclicks" in text(shuffy))
    assert typed(capfd, "status") == (0, "shuffy is running with 2 apps. The menu is open.\n")
    game = tmp_path / "my-game"
    assert typed(capfd, "new", str(game))[0] == 0
    code, said = typed(capfd, "install", str(game), "--yes")
    assert code == 0 and "my-game 0.1.0 is installed." in said, said
    assert typed(capfd, "install", str(game), "--yes")[0] == 0         # moves the link from one version to the next
    assert "com.example.my-game" in typed(capfd, "list")[1]
    assert (paths.CARD / "var/lib/shuffy/apps").is_dir() and (paths.RUN / "shuffy/command.sock").exists()
    assert typed(capfd, "run", "my-game")[0] == 0
    until(lambda: "Turn to count" in text(shuffy))
    shuffy.ask("turn", steps=3)
    until(lambda: (paths.CARD / "var/lib/shuffy/data/com.example.my-game").is_dir())
    code, said = typed(capfd, "remove", "my-game", "--yes", "--delete-data")
    assert code == 0 and "What it saved" not in said, said
    assert not (paths.CARD / "var/lib/shuffy/data/com.example.my-game").exists()
    assert typed(capfd, "install", str(tmp_path / "nothing"), "--yes")[0] == 1
    shuffy.ask("battery", there=False)
    shuffy.ask("battery", there=True)
    shuffy.ask("on")
    until(lambda: "Aclicks" in text(shuffy))
    assert typed(capfd, "status")[0] == 0      # the socket of the one that was cut off is not in the way


SAVES = """
from shuffy import FilesError
said = []
@app.on_select
def save():
    try:
        with app.files.open("music/sent.txt", "xb") as f: f.write(b"a song")
        said.append(" ".join(e.name for e in app.files.list()) + " " + str(app.files.free() > 10**9))
    except FilesError as exc: said.append(str(exc))
app.on_draw(lambda s: (s.text(0, 0, "saver"), [s.text(0, 14 + 12 * i, t) for i, t in enumerate(said)]))
"""


@needs_os
def test_an_app_saves_in_the_shared_folder(shuffy, tmp_path):
    """music/ of the shared folder is the folder MPD plays from, on every kind of computer."""
    app(tmp_path / "os", "Asaver", SAVES)
    toml = tmp_path / "os" / "apps" / "asaver" / "shuffy.toml"
    toml.write_text(toml.read_text() + 'permissions = ["files-write"]\n')
    shuffy.ask("load", source=str(tmp_path / "os"))
    song = paths.CARD / "srv" / "music" / "sent.txt"
    song.unlink(missing_ok=True)
    shuffy.ask("on")
    until(lambda: "Aclicks" in text(shuffy))
    shuffy.ask("turn", steps=1)
    until(lambda: "Asaver" in text(shuffy))
    press(shuffy, 0.15)
    until(lambda: "saver" in text(shuffy) and "Asaver" not in text(shuffy))
    press(shuffy, 0.15)
    until(lambda: "music True" in text(shuffy))
    assert song.read_bytes() == b"a song"
    time.sleep(0.6)
    press(shuffy, 0.15)
    until(lambda: "That name is taken" in text(shuffy))
    song.unlink()


@pytest.fixture
def long_home(monkeypatch):
    home = Path(tempfile.mkdtemp(prefix="emu")).resolve() / ("long " * 20 + "x")
    home.mkdir()
    yield home
    shutil.rmtree(home.parent, ignore_errors=True)


@needs_os
def test_a_long_path_to_the_emulators_folder(long_home, tmp_path):
    """A Mac allows 103 letters for the path of a socket."""
    folder = tmp_path / "os"
    shutil.copytree(OS, folder, ignore=shutil.ignore_patterns("__pycache__", ".venv", "tests", "apps", "*.egg-info"))
    app(folder, "Aclicks", CLICKS)
    env = {**os.environ, "SHUFFY_EMU_HOME": str(long_home), "PYTHONPATH": str(paths.PACKAGE.parent)}

    def emu(*words):
        return subprocess.run([sys.executable, "-m", "shuffy_emulator", *words], env=env, capture_output=True, text=True, timeout=60)
    try:
        emu("load", str(folder))
        assert "Aclicks" in emu("do", 'wait "Aclicks", see').stdout
        assert "is running" in emu("shuffy", "status").stdout
        assert "cannot reach" not in emu("log", "50").stdout
    finally:
        emu("stop")
