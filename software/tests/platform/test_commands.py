"""The commands as a person types them: what they ask, say and return."""

import json
import os
import pty
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import make_wheel
from test_installer import SNAKE, Shop

from shuffy import commands, fetch
from shuffy.cli import main
from shuffy.package import pack


class Terminal:
    """Runs a command and answers its questions. No answers: there is no terminal."""

    def __init__(self, shop, monkeypatch, capsys):
        self.capsys, self.questions, self.answers = capsys, [], []
        monkeypatch.setattr(commands, "make_installer", shop.new)
        monkeypatch.setattr(commands, "is_terminal", lambda: bool(self.answers))
        monkeypatch.setattr("builtins.input", self._input)

    def _input(self, question=""):
        self.questions.append(question)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def __call__(self, *line, answers=(), ok=True, longest=2):
        self.questions, self.answers = [], list(answers)
        code = main([str(word) for word in line])
        out, err = self.capsys.readouterr()
        assert (code == 0) == ok, (code, out, err)
        assert "Traceback" not in out + err and not self.answers
        if not ok:
            assert err and len(err.splitlines()) <= longest, err
        return out + err


@pytest.fixture
def shop(tmp_path, web):
    return Shop(tmp_path, web)


@pytest.fixture
def run(shop, monkeypatch, capsys):
    return Terminal(shop, monkeypatch, capsys)


def test_install_asks_and_says_what_it_may(shop, run):
    folder = shop.app(permissions=["sound", "network"])
    out = run("install", folder, answers=["n"], ok=False)
    assert "Nothing was changed" in out and shop.ids() == []
    out = run("install", folder, answers=["y"])
    assert "Snake 1.0.0" in out and "play sounds, use the internet" in out and "app list" in out
    assert shop.ids() == [(SNAKE, "1.0.0", "file")] and len(run.questions) == 1


def test_from_the_list_says_nothing_about_strangers(shop, run):
    shop.list_app(shop.app())
    assert "nobody" not in run("install", "snake", answers=["yes"])
    assert "nobody" in run("install", shop.app(app_id="io.x.y"), "--yes")


def test_older_version_is_named(shop, run):
    run("install", shop.app("1.3.0"), "--yes")
    assert "1.2.0 replaces 1.3.0" in run("install", shop.app("1.2.0"), answers=["y"])
    assert shop.ids()[0][1] == "1.2.0"


def test_no_terminal_changes_nothing(shop, run):
    assert "--yes" in run("install", shop.app(), ok=False)
    assert shop.ids() == []
    run("install", shop.app(), "--yes")
    assert "--yes" in run("remove", "snake", ok=False)
    assert len(shop.ids()) == 1


@pytest.mark.parametrize("answer", [KeyboardInterrupt(), EOFError()])
def test_ctrl_c_changes_nothing(shop, run, answer):
    assert "Nothing was changed" in run("install", shop.app(), answers=[answer], ok=False)
    assert shop.ids() == []


def test_ctrl_c_while_installing(shop, run, monkeypatch):
    run("install", shop.app(), "--yes")
    monkeypatch.setattr("shuffy.installer.get_packages", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt))
    assert "Nothing was changed" in run("install", shop.app("2.0.0"), "--yes", ok=False)
    assert shop.ids()[0][1] == "1.0.0"


def test_ctrl_c_after_it_was_installed(shop, run, monkeypatch):
    def new():
        installer = shop.installer
        installer.changed = lambda: (_ for _ in ()).throw(KeyboardInterrupt)
        return installer
    monkeypatch.setattr(commands, "make_installer", new)
    out = run("install", shop.app(), "--yes", ok=False)
    assert "Nothing was changed" not in out and len(shop.ids()) == 1


def test_same_id_from_another_source_is_asked_even_with_yes(shop, run):
    run("install", shop.app(), "--yes")
    link = shop.link(shop.app("2.0.0"))
    assert "remove" in run("install", link, "--yes", ok=False)
    assert "remove" in run("install", link, ok=False)
    assert shop.ids()[0][1] == "1.0.0"
    assert "saved" in run("install", link, answers=["y"])
    assert shop.ids()[0][1] == "2.0.0"


def test_remove(shop, run):
    save = shop.data / SNAKE / "save.json"

    def again():
        run("install", shop.app(), "--yes")
        save.parent.mkdir(parents=True, exist_ok=True)
        save.write_text("1")
    again()
    assert "Nothing was changed" in run("remove", "snake", answers=["n"], ok=False)
    run("remove", "snake", answers=["y", ""])
    assert shop.ids() == [] and save.exists() and "saved" in run.questions[1]
    again()
    run("remove", "snake", answers=["y", "y"])
    assert not save.exists()
    again()
    assert str(save.parent) in run("remove", "snake", "--yes") and save.exists()
    again()
    run("remove", "snake", "--yes", "--delete-data")
    assert not save.exists()
    run("install", shop.app(), "--yes")
    run("remove", "snake", answers=["y"])               # nothing saved: no second question


def test_remove_a_broken_app(shop, run):
    app = shop.install(shop.app())
    (app.manifest.folder / "shuffy.toml").unlink()
    run("remove", SNAKE, "--yes")
    assert list((shop.tmp / "root" / "apps").iterdir()) == []


def test_list(shop, run):
    run("install", shop.app(), "--yes")
    lines = run("list").splitlines()
    assert any("Snake" in l and "1.0.0" in l and SNAKE in l and "from a file" in l for l in lines)
    assert any("Music" in l and "part of shuffy" in l for l in lines)


def test_update_asks_only_for_more_permissions(shop, run):
    shop.list_app(shop.app())
    run("install", "snake", "--yes")
    assert "up to date" in run("update")
    shop.list_app(shop.app("1.1.0"))
    assert "1.1.0" in run("update") and shop.ids()[0][1] == "1.1.0"
    shop.list_app(shop.app("1.2.0", permissions=["wifi"]))
    assert "change the Wi-Fi" in run("update", ok=False, longest=3)            # nobody there to ask
    assert shop.ids()[0][1] == "1.1.0"
    run("update", "snake", answers=["n"])
    assert shop.ids()[0][1] == "1.1.0" and "change the Wi-Fi" in run.questions[0]
    run("update", "snake", answers=["y"])
    assert shop.ids()[0][1] == "1.2.0"
    shop.list_app(shop.app("1.3.0", permissions=["wifi", "sound"]))
    run("update", "--yes")
    assert shop.ids()[0][1] == "1.3.0"


def test_update_goes_on_after_a_failure(shop, run, tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "PIP_SOURCE", ("--no-index", "--find-links", str(tmp_path / "wheels")))
    make_wheel(tmp_path / "wheels", "other")
    for name in ("one", "two", "three"):
        run("install", shop.link(shop.app(app_id=f"io.{name}", name=name), f"/{name}.zip"), "--yes")
    shop.web.pages.pop("/one.zip")
    shop.link(shop.app("2.0.0", app_id="io.two", name="two", requires=["missingthing"]), "/two.zip")
    shop.link(shop.app("2.0.0", app_id="io.three", name="three"), "/three.zip")
    out = run("update", ok=False)
    assert "one: There is nothing at this address" in out and "missingthing" in out
    assert [v for _, v, _ in shop.ids()] == ["1.0.0", "2.0.0", "1.0.0"]


def test_update_of_one_app(shop, run):
    run("install", shop.app(), "--yes")
    assert "installed from a file" in run("update", "snake")
    assert "installed from a file" in run("update")
    assert "part of shuffy" in run("update", "music")
    assert "not installed" in run("update", "nothing", ok=False)


def test_pack_prints_an_entry_that_installs(shop, run, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = run("pack", shop.app("1.2.3", permissions=["sound"]))
    file = tmp_path / "snake-1.2.3.zip"
    entry = json.loads(out[out.index("{"):out.rindex("}") + 1])
    assert entry["url"] == entry["summary"] == "" and entry["size"] == file.stat().st_size
    shop.web.pages["/release.zip"] = file.read_bytes()
    shop.entries = [{**entry, "url": shop.web.url + "/release.zip"}]
    shop.list_entries()
    run("install", "snake", "--yes")
    assert shop.ids() == [(SNAKE, "1.2.3", "catalog")]
    run("pack", shop.app(), "-o", tmp_path / "other.zip")
    assert (tmp_path / "other.zip").exists()


def test_messages_are_one_or_two_lines(shop, run, tmp_path):
    (tmp_path / "bad.zip").write_text("no")
    (tmp_path / "empty").mkdir()
    for line in (["install", "nothing"], ["install", tmp_path / "bad.zip"], ["install", tmp_path / "empty"],
                 ["install", shop.web.url + "/missing"], ["install", "http://example.com/x"],
                 ["install", shop.app(app_id="shuffy.x")], ["install", ""],
                 ["remove", "nothing"], ["remove", "music"], ["pack", tmp_path / "empty"], ["pack", tmp_path / "gone"],
                 ["pack", shop.app(), "-o", tmp_path / "gone" / "x.zip"]):
        run(*line, "--yes", ok=False) if line[0] != "pack" else run(*line, ok=False)


def test_no_right_to_write(shop, run):
    run("install", shop.app(), "--yes")
    root = shop.tmp / "root"
    root.chmod(0o555)
    (root / "lock").chmod(0o444)
    try:
        assert "sudo" in run("install", shop.app("2.0.0"), "--yes", ok=False)
        assert "sudo" in run("remove", "snake", "--yes", ok=False)
    finally:
        root.chmod(0o755)


def shuffy(tmp_path, *line, **options):
    env = {**os.environ, "HOME": str(tmp_path), "SHUFFY_ROOT": str(tmp_path / "root")}
    return subprocess.run([sys.executable, "-m", "shuffy.cli", *map(str, line)], env=env, capture_output=True,
                          text=True, timeout=30, cwd=Path(__file__).parents[2], **options)


def test_the_real_command(shop, tmp_path):
    folder = shop.app()
    r = shuffy(tmp_path, "install", folder, input="y\n")          # a pipe is not a terminal
    assert r.returncode == 1 and "--yes" in r.stderr
    main_end, terminal = pty.openpty()
    try:
        os.write(main_end, b"y\n")
        r = shuffy(tmp_path, "install", folder, stdin=terminal)
    finally:
        os.close(main_end)
        os.close(terminal)
    assert r.returncode == 0, r.stderr
    out = shuffy(tmp_path, "list").stdout
    assert SNAKE in out and "Breakout" in out and "Settings" in out
    assert (tmp_path / "root" / "apps" / SNAKE).is_symlink()
    assert shuffy(tmp_path, "remove", "snake", "--yes").returncode == 0


def test_list_into_a_closed_pipe(tmp_path):
    env = {**os.environ, "SHUFFY_ROOT": str(tmp_path / "root")}
    r = subprocess.run(f"{sys.executable} -m shuffy.cli list | head -0", shell=True, env=env, capture_output=True,
                       text=True, cwd=Path(__file__).parents[2])
    assert "Traceback" not in r.stderr


def test_pack_matches_what_install_makes(shop, tmp_path):
    folder = shop.app()
    assert pack(shop.install(folder).manifest.folder) == pack(folder)


def test_what_a_removed_app_saved_is_not_given_away(shop, run):
    save = shop.data / SNAKE / "save.json"
    run("install", shop.app(), "--yes")
    save.parent.mkdir(parents=True)
    save.write_text("mine")
    run("remove", "snake", "--yes")
    link = shop.link(shop.app())
    out = run("install", link, "--yes", ok=False)
    assert "saved" in out and f"shuffy remove {SNAKE} --delete-data" in out and shop.ids() == []
    assert "saved" in run("install", link, answers=["n"], ok=False)
    run("remove", SNAKE, "--delete-data", "--yes")          # exactly what the message says
    assert not save.exists()
    run("install", link, "--yes")
    assert len(shop.ids()) == 1


def test_it_says_that_apps_are_not_locked_in(shop, run):
    shop.list_app(shop.app())
    assert "whatever you can" in run("install", "snake", "--yes")


def test_what_pip_says_stays_away_unless_asked_for(shop, run, tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "PIP_SOURCE", ("--no-index", "--find-links", str(tmp_path)))
    env = {**os.environ, "SHUFFY_ROOT": str(tmp_path / "r"), "HOME": str(tmp_path)}
    code = ("import sys\nfrom shuffy import fetch\nfrom shuffy.cli import main\n"
            f"fetch.PIP_SOURCE = ('--no-index', '--find-links', {str(tmp_path)!r})\nsys.exit(main(sys.argv[1:]))")
    folder = shop.app(requires=["missingthing"])
    for options, expected in (([], False), (["--verbose"], True)):
        r = subprocess.run([sys.executable, "-c", code, "install", str(folder), "--yes", *options], env=env,
                           capture_output=True, text=True, cwd=Path(__file__).parents[2])
        assert r.returncode == 1 and "missingthing" in r.stderr
        assert ("No matching distribution" in r.stderr) == expected, r.stderr


def test_unreadable_file_is_named(shop, run):
    folder = shop.app()
    (folder / "main.py").chmod(0)
    for command in ("pack", "install"):
        out = run(command, folder, ok=False)
        assert "main.py cannot be read" in out and "sudo" not in out and "None" not in out
