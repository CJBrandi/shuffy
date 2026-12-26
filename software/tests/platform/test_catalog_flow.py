"""The apps of the app list on their way onto a shuffy: find, install, start, update, remove.

With a copy of the list on this computer (SHUFFY_CATALOG), so it works before anything is online.
Once with the Apps screen, only by knob and by looking, and once with the command.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import APPS, Person, on_screen

from shuffy.core.app_service import AppService
from shuffy.core.command import CommandServer
from shuffy.installer import Installer
from shuffy.package import pack
from shuffy.store import Store

CATALOG = Path(__file__).resolve().parents[3] / "catalog"
MOONGUARD, TIMER = "io.github.cjbrandi.moonguard", "io.github.cjbrandi.timer"


class Copy:
    """The list and its packed files on a web server here. Only the addresses differ."""

    def __init__(self, tmp_path, web):
        self.tmp, self.web = tmp_path, web
        self.entries = json.loads((CATALOG / "index.json").read_text())["apps"]
        for entry in self.entries:
            name = entry["url"].rsplit("/", 1)[1]
            web.pages[f"/{name}"] = (CATALOG / "packages" / name).read_bytes()
            entry["url"] = f"{web.url}/{name}"
        self.write()

    def write(self):
        self.web.pages["/index.json"] = json.dumps({"version": 1, "apps": self.entries}).encode()

    def newer(self, app_id: str, version="1.0.1"):
        """Publish the app once more with a higher number, as publishing.md says."""
        short = app_id.rsplit(".", 1)[1]
        folder = self.tmp / "newer" / short
        shutil.copytree(CATALOG / "apps" / short, folder, ignore=shutil.ignore_patterns("__pycache__"))
        toml = folder / "shuffy.toml"
        toml.write_text(toml.read_text().replace('version = "1.0.0"', f'version = "{version}"'))
        data = pack(folder)
        self.web.pages[f"/{short}-{version}.zip"] = data
        entry = next(e for e in self.entries if e["id"] == app_id)
        entry.update(version=version, url=f"{self.web.url}/{short}-{version}.zip", size=len(data),
                     sha256=hashlib.sha256(data).hexdigest())
        self.write()


@pytest.fixture
def online(tmp_path, web, monkeypatch):
    copy = Copy(tmp_path, web)
    monkeypatch.setenv("SHUFFY_CATALOG", web.url + "/index.json")
    return copy


def saved_things(data: Path):
    """As if both apps had been used before."""
    for app_id, name, text in ((MOONGUARD, "best.json", "57"),
                               (TIMER, "timer.json", '{"length": 420, "state": "set"}')):
        (data / app_id).mkdir(parents=True, exist_ok=True)
        (data / app_id / name).write_text(text)


def test_with_the_knob(online, rig, tmp_path):
    store, data = Store(tmp_path / "root"), tmp_path / "data"
    service = AppService(Installer(store, APPS, data))
    p = Person(rig, tmp_path, "apps", more=[service])
    fixed = list(p.r.core.apps)
    commands = CommandServer(tmp_path / "unused", p.r.core, p.r.runner,
                             lambda: fixed + [a.manifest for a in store.apps()])
    service.installer.changed = commands.tell

    def versions():
        return {a.manifest.name: a.manifest.version for a in store.apps()}

    def apps_again():
        p.push("home")
        p.r.core.launch("shuffy.apps")
        p.r.until(lambda: p.r.core._greeted)
        p.sees(chosen="Get apps")

    def start_both():
        """From the menu, the app's own first picture."""
        for app_id, words in ((MOONGUARD, "Best 57"), (TIMER, "7:00")):
            p.r.core.launch(app_id)
            if words == "7:00":         # in big digits: look for the line below them
                words = "turn, then click"
            p.r.until(lambda: on_screen(p.r.shown[-1], words))
            p.push("home")

    p.sees("Apps", chosen="Get apps")
    p.click()                                   # find
    p.sees(" Timer", chosen=" Moonguard")
    for name in ("Moonguard", "Timer"):         # install
        p.choose(f" {name}")
        p.sees(chosen="Install 1.0.0")
        p.click()
        if name == "Timer":
            p.sees("It wants to:", "- play sounds")
            p.click()
        p.sees(f"Install {name}?")
        p.turn(1), p.click()
        p.sees("installed.")                 # "Moonguard is installed." takes two lines
        p.click()
        p.sees(chosen=f"*{name}")
    assert versions() == {"Moonguard": "1.0.0", "Timer": "1.0.0"}
    p.push("home")
    assert [a.name for a in p.r.core.apps] == ["Apps", "Moonguard", "Timer"]
    saved_things(data)
    start_both()

    online.newer(MOONGUARD)                     # update
    online.newer(TIMER)
    apps_again()
    p.choose("Updates")
    p.sees("Moonguard", "Timer", "1.0.1", chosen="Update all")
    p.click()
    p.sees("2 apps updated")
    assert versions() == {"Moonguard": "1.0.1", "Timer": "1.0.1"}
    start_both()                                # what they saved is still there

    for name, app_id in (("Moonguard", MOONGUARD), ("Timer", TIMER)):       # remove
        apps_again()
        p.choose("Installed apps")
        p.sees(chosen="Moonguard" if name == "Moonguard" else "Timer")
        p.click(), p.choose("Remove")
        p.sees(f"Remove {name}?"), p.turn(1), p.click()
        p.sees("Its saved data:", chosen="Keep")
        p.turn(1), p.click()
        p.sees(f"{name} is removed.")
        assert not (data / app_id).exists()
    assert versions() == {}
    p.push("home")
    assert [a.name for a in p.r.core.apps] == ["Apps"]


def test_with_the_command(online, rig, tmp_path):
    env = {**os.environ, "HOME": str(tmp_path), "SHUFFY_ROOT": str(tmp_path / "root")}
    data = tmp_path / ".cache" / "shuffy-sim"
    store = Store(tmp_path / "root")

    def shuffy(*line):
        r = subprocess.run([sys.executable, "-m", "shuffy.cli", *line], env=env, capture_output=True, text=True,
                           timeout=30, cwd=Path(__file__).parents[2])
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout

    def start_both():
        apps = [a.manifest for a in store.apps()]
        r = rig(*apps)
        for app_id, words in ((MOONGUARD, "Click to start"), (TIMER, "turn, then click")):
            r.core.launch(app_id)
            r.until(lambda: r.core._greeted and on_screen(r.shown[-1], words))
        r.close()

    for name in ("moonguard", "Timer"):
        assert "1.0.0 is installed." in shuffy("install", name, "--yes")
    listed = shuffy("list")
    assert MOONGUARD in listed and TIMER in listed and "from the app list" in listed
    start_both()
    assert "Everything is up to date." in shuffy("update")

    saved_things(data)
    online.newer(MOONGUARD)
    online.newer(TIMER)
    said = shuffy("update")
    assert "Moonguard: 1.0.0 is now 1.0.1" in said and "Timer: 1.0.0 is now 1.0.1" in said
    assert (data / MOONGUARD / "best.json").read_text() == "57"
    start_both()

    assert "What it saved is still in" in shuffy("remove", "moonguard", "--yes")
    shuffy("remove", "timer", "--delete-data", "--yes")
    assert store.apps() == [] and (data / MOONGUARD).exists() and not (data / TIMER).exists()
    shuffy("install", "moonguard", "--yes")             # what it saved is its own again
    assert (data / MOONGUARD / "best.json").read_text() == "57"
