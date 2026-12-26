"""push, uninstall and update --system, as a person types them. ssh, scp and the system are recorded, nothing is really done."""

import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import write_app

from shuffy import commands, device_commands, store
from shuffy.cli import main
from shuffy.services import system as system_module


class Computer:
    def __init__(self, tmp, monkeypatch, capsys):
        self.tmp, self.capsys, self.ran, self.fails, self.answers = tmp, capsys, [], (), []
        monkeypatch.setattr(device_commands, "run", self.run)
        monkeypatch.setattr(commands, "is_terminal", lambda: bool(self.answers))
        monkeypatch.setattr("builtins.input", lambda question="": self.answers.pop(0))
        self.monkeypatch = monkeypatch
        monkeypatch.setattr(store, "DEVICE", tmp / "device"), monkeypatch.setattr(store, "SYSTEMD", tmp)
        monkeypatch.setattr(device_commands, "is_root", lambda: True)

    def be_a_shuffy(self, root=True):
        (self.tmp / "device").touch()
        self.monkeypatch.setattr(device_commands, "is_root", lambda: root)
        self.monkeypatch.setattr(commands, "is_root", lambda: root)

    def run(self, command, **options):
        self.ran.append(command)
        return subprocess.CompletedProcess(command, 1 if command[0] in self.fails else 0)

    def __call__(self, *line, answers=(), ok=True):
        self.ran.clear()
        self.answers = list(answers)
        code = main([str(w) for w in line])
        out, err = self.capsys.readouterr()
        assert (code == 0) == ok, (code, out, err)
        assert ok or err
        return out + err


@pytest.fixture
def computer(tmp_path, monkeypatch, capsys):
    return Computer(tmp_path, monkeypatch, capsys)


# -- push --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("folder", ["breakout", "my game's; rm -rf x"])
def test_push_order_and_quoting(computer, folder):
    write_app(computer.tmp / folder, "print(1)", name="My; game", app_id="com.example.game")
    computer("push", computer.tmp / folder, "pi@shuffy.local")
    copy, remote = computer.ran
    assert copy[0] == "scp" and copy[-1].startswith("pi@shuffy.local:") and copy[-2].endswith(".zip")
    assert remote[:3] == ["ssh", "-t", "pi@shuffy.local"] and len(remote) == 4
    place = copy[-1].split(":", 1)[1]
    assert shlex.split(remote[3].split("&&")[0]) == ["sudo", "shuffy", "install", "--yes", place] and "sudo shuffy run com.example.game" in remote[3]
    assert "My; game" not in remote[3] and "rm -rf" not in remote[3] and shlex.quote(place) == place


@pytest.mark.parametrize("to", ["-oProxyCommand=x", "pi@-x", "a b", "", "x;y", "pi@host:22"])
def test_push_refuses_what_is_no_computer(computer, to):
    write_app(computer.tmp / "game", "print(1)", name="Game", app_id="com.example.game")
    computer("push", computer.tmp / "game", "--", to, ok=False)
    assert computer.ran == []


def test_push_stops_at_the_first_failure(computer):
    (computer.tmp / "empty").mkdir()
    computer("push", computer.tmp / "empty", "shuffy.local", ok=False)
    assert computer.ran == []
    write_app(computer.tmp / "game", "print(1)", name="Game", app_id="com.example.game")
    computer.fails = ("scp",)
    assert "copied" in computer("push", computer.tmp / "game", "shuffy.local", ok=False)
    assert [c[0] for c in computer.ran] == ["scp"]
    computer.fails = ("ssh",)
    computer("push", computer.tmp / "game", "shuffy.local", ok=False)


def test_push_without_ssh_on_this_computer(computer, monkeypatch):
    write_app(computer.tmp / "game", "print(1)", name="Game", app_id="com.example.game")

    def missing(command, **options):
        raise FileNotFoundError(command[0])
    monkeypatch.setattr(device_commands, "run", missing)
    assert "scp" in computer("push", computer.tmp / "game", "shuffy.local", ok=False)


# -- on the device only --------------------------------------------------------------------------------

@pytest.mark.parametrize("line", [["uninstall"], ["update", "--system"], ["update", "--shuffy"]])
def test_only_on_a_shuffy(computer, line):
    assert "only on a shuffy" in computer(*line, ok=False) and computer.ran == []


@pytest.mark.parametrize("line", [["uninstall", "--yes"], ["update", "--system"], ["update", "--shuffy"], ["install", "x.zip"], ["remove", "x"], ["update"]])
def test_without_root_says_sudo(computer, line):
    computer.be_a_shuffy(root=False)
    out = computer(*line, ok=False)
    assert "sudo shuffy" in out and computer.ran == [] and len(out.splitlines()) == 1


def test_a_computer_needs_no_root(computer, monkeypatch):
    monkeypatch.setattr(commands, "is_root", lambda: False)
    assert "sudo" not in computer("install", computer.tmp / "missing.zip", ok=False)


def test_update_system(computer):
    computer.be_a_shuffy()
    assert "off and on" in computer("update", "--system")
    assert [c[:2] for c in computer.ran] == [["dpkg", "--force-confold"], ["apt-get", "update"], ["apt-get", "-y"]] and computer.ran[-1][-1] == "full-upgrade"
    computer.fails = ("apt-get",)
    computer("update", "--system", ok=False)
    assert len(computer.ran) == 2


def test_update_one_thing_at_a_time(computer):
    computer.be_a_shuffy()
    for more in (["snake"], ["--shuffy"]):
        assert "one" in computer("update", "--system", *more, ok=False) and computer.ran == []


def test_update_shuffy_runs_the_one_line_installer(computer, monkeypatch):
    computer.be_a_shuffy()
    seen = []

    def download(url, to, limit, *rest):
        seen.append(url)
        Path(to).write_text("#!/bin/sh\n")
    monkeypatch.setattr(device_commands, "download", download)
    computer("update", "--shuffy")
    assert seen == ["https://raw.githubusercontent.com/CJBrandi/shuffy/main/install.sh"] and computer.ran[0][0] == "sh"


# -- uninstall -------------------------------------------------------------------------------------------

@pytest.fixture
def shuffy(computer, monkeypatch):
    computer.be_a_shuffy()
    computer.did = []
    for name in ("PROGRAM", "ROOT", "APPS_DATA"):
        place = computer.tmp / name
        (place / "x").mkdir(parents=True)
        monkeypatch.setattr(device_commands, name, place)

    monkeypatch.setattr(device_commands, "PRIVATE", computer.tmp / "private")
    (computer.tmp / "private/APPS_DATA/x").mkdir(parents=True)

    class Setup:
        def restore(self):
            computer.did.append("restore")
            assert (computer.tmp / "PROGRAM").exists()      # the program is still there if this fails
            return ["/etc/mpd.conf"]
    monkeypatch.setattr(device_commands, "SystemSetup", Setup)
    return computer


def there(computer):
    return [n for n in ("PROGRAM", "ROOT", "APPS_DATA") if (computer.tmp / n).exists()]


def test_uninstall_asks_and_no_changes_nothing(shuffy):
    assert "Nothing was changed" in shuffy("uninstall", answers=["n"], ok=False)
    assert "Nothing was changed" in shuffy("uninstall", ok=False)       # nobody to ask
    assert shuffy.did == [] and shuffy.ran == [] and len(there(shuffy)) == 3


@pytest.mark.parametrize("line, answers, stays", [
    (["--yes"], [], ["ROOT", "APPS_DATA"]),
    (["--yes", "--delete-data"], [], []),
    ([], ["y", "n"], ["ROOT", "APPS_DATA"]),
    ([], ["y", "y"], []),
])
def test_uninstall(shuffy, line, answers, stays):
    out = shuffy("uninstall", *line, answers=answers)
    assert (shuffy.tmp / "private/APPS_DATA").exists() == ("APPS_DATA" in stays)
    assert "sudo reboot" in out and "poweroff" not in out        # what lets go of the power at a shutdown is gone too
    assert shuffy.did == ["restore"] and there(shuffy) == stays
    assert ["systemctl", "stop", "shuffy.service"] in shuffy.ran
    assert "/etc/mpd.conf" in out and "/srv/music" in out and "off" in out      # it says what stays, and that it has to be switched off


# -- is there something newer? -----------------------------------------------------------------------------

@pytest.mark.parametrize("answer, words", [
    ({"tag_name": "v0.3.0"}, "0.3.0"), ({"tag_name": "v0.2.0"}, "newest"), ({"tag_name": "v0.1.9"}, "newest"), ({"tag_name": "v0.2.0-beta"}, "No answer"),
    ({}, "No answer"), ([], "No answer"), ("rubbish", "No answer"), (404, "no release"), (500, "No answer")])
def test_check_update(web, monkeypatch, tmp_path, answer, words):
    monkeypatch.setattr(system_module, "RELEASES", web.url + "/latest")
    monkeypatch.setattr(system_module, "version", lambda: "0.2.0")
    if not isinstance(answer, int):
        web.pages["/latest"] = (answer if isinstance(answer, str) else json.dumps(answer)).encode()
    elif answer == 500:
        monkeypatch.setattr(system_module, "RELEASES", "http://127.0.0.1:9/latest")
    text = system_module.look_for_update()
    assert words.lower() in text.lower().replace("\n", " ")
    assert len(text.split("\n")) <= 5 and all(len(line) <= 21 for line in text.split("\n"))


def test_the_command_starts_where_there_are_no_unix_users():
    """Windows has no grp and pwd, and no os.chown and the like. The emulator runs this command there."""
    code = "import os, sys; sys.modules['grp'] = sys.modules['pwd'] = None; " \
           "[delattr(os, n) for n in ('chown', 'lchown', 'geteuid', 'getuid', 'getgid', 'fork', 'killpg', 'setsid', 'sync') if hasattr(os, n)]; from shuffy.cli import main; main(['--help'])"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(__file__).parents[2])
    assert done.returncode == 0, done.stderr
