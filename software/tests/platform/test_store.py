import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import write_app

from shuffy import store as store_module
from shuffy.store import Busy, Store, default_root


def put(store, version="1.0.0", app_id="test.demo", source="file"):
    """Install an app whose files all contain its version."""
    with store.changing():
        place = store.new_place()
        write_app(place / "app", version, app_id=app_id)
        toml = place / "app" / "shuffy.toml"
        toml.write_text(toml.read_text().replace('"1.0.0"', f'"{version}"'))
        (place / "app" / "data.txt").write_text(version)
        return store.switch(place, source)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "root")


def test_install_update_remove(store):
    assert store.apps() == [] and store.get("test.demo") is None
    first = put(store, source="github.com/someone/demo")
    assert store.apps() == [first] == [store.get("test.demo")]
    assert first.source == "github.com/someone/demo" and first.manifest.version == "1.0.0"
    assert (first.manifest.folder / "main.py").read_text() == "1.0.0" and first.manifest.packages is None
    put(store, app_id="test.another")
    second = put(store, "2.0.0")
    assert store.get("test.demo") == second and second.manifest.folder != first.manifest.folder
    assert [a.manifest.id for a in store.apps()] == ["test.another", "test.demo"]
    with store.changing():
        store.remove("test.demo")
    assert [a.manifest.id for a in store.apps()] == ["test.another"]
    with pytest.raises(KeyError), store.changing():
        store.remove("test.demo")


def test_packages_are_found(store):
    with store.changing():
        place = store.new_place()
        write_app(place / "app", "")
        (place / "packages").mkdir()
        store.switch(place, "file")
    m = store.get("test.demo").manifest
    assert m.packages == m.folder.parent / "packages"


def test_replaced_version_stays_until_the_next_change(store):
    old = put(store).manifest.folder
    put(store, "2.0.0")
    assert (old / "main.py").exists()       # the app may still be open
    with store.changing():
        assert not old.exists()
    assert len(list((store.root / "store").iterdir())) == 1


def test_failed_change_leaves_the_old_version(store):
    put(store)
    with pytest.raises(OSError), store.changing():
        (store.new_place() / "app").mkdir()
        raise OSError("disk full")
    assert store.get("test.demo").manifest.version == "1.0.0"
    with store.changing():
        assert len(list((store.root / "store").iterdir())) == 1


def test_everything_is_on_the_disk_before_the_switch(store, monkeypatch):
    done = []
    monkeypatch.setattr(store_module.os, "sync", lambda: done.append("sync"))
    real = os.replace
    monkeypatch.setattr(store_module.os, "replace", lambda *a: (done.append("replace"), real(*a)))
    put(store)
    assert done == ["sync", "replace", "sync"]


KILLER = """
# Update 1.0.0 to 2.0.0 again and again. The n-th time, die at the n-th change to the disk.
import os, shutil, signal, sys
from pathlib import Path
sys.path[:0] = [sys.argv[2]]
from test_store import put
from shuffy.store import Store
tmp = Path(sys.argv[1])
os.sync = lambda: None      # slow, and only a power cut needs it: see the test before this one
CHANGES = {"open", "os.mkdir", "os.rename", "os.symlink", "os.link", "os.remove", "os.rmdir", "os.chmod", "os.truncate"}
state = {"left": None}
def hook(event, args):
    if state["left"] is not None and event in CHANGES:
        if state["left"] == 0:
            os.kill(os.getpid(), signal.SIGKILL)
        state["left"] -= 1
sys.addaudithook(hook)
versions = []
for n in range(1000):
    root = tmp / str(n)
    store = Store(root)
    put(store, "0.9.0"); put(store, "1.0.0")            # so that there is something to clean up as well
    if (child := os.fork()) == 0:
        state["left"] = n
        put(store, "2.0.0")
        os._exit(0)
    killed = os.waitpid(child, 0)[1] != 0
    [app] = store.apps()
    texts = {p.read_text() for p in app.manifest.folder.iterdir() if p.name != "shuffy.toml"}
    assert texts == {app.manifest.version} and app.manifest.version in ("1.0.0", "2.0.0"), (n, texts)
    versions.append(app.manifest.version)
    with store.changing():
        pass
    assert len(list((root / "store").iterdir())) == 1 and len(list((root / "apps").iterdir())) == 1, n
    shutil.rmtree(root)
    if not killed:
        break
assert versions == sorted(versions)
print(n, versions.count("1.0.0"), versions.count("2.0.0"))
"""


def test_killed_at_any_moment_leaves_old_or_new(tmp_path):
    p = subprocess.run([sys.executable, "-c", KILLER, str(tmp_path), str(Path(__file__).parent)],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    moments, old, new = map(int, p.stdout.split())
    assert moments > 10 and old > 5 and new >= 1


HOLDER = """
import sys, time
from pathlib import Path
from shuffy.store import Store
with Store(Path(sys.argv[1])).changing():
    print("has it", flush=True)
    time.sleep(60)
"""


def test_two_changes_at_once(store):
    p = subprocess.Popen([sys.executable, "-c", HOLDER, str(store.root)], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline() == "has it\n"
        with pytest.raises(Busy), store.changing():
            pass
        assert store.apps() == []               # looking is always possible
        p.send_signal(signal.SIGKILL)
        p.wait()
        put(store)
        with store.changing(), pytest.raises(Busy), Store(store.root).changing():
            pass                                # also within one program
    finally:
        p.kill()
        p.stdout.close()
        p.wait()


def test_broken_app_does_not_hide_the_others(store, caplog):
    put(store, app_id="test.good")
    for name in ("no-toml", "rubbish", "other-id"):
        app = put(store, app_id=f"test.{name}")
        place = app.manifest.folder.parent
        if name == "no-toml":
            (place / "app" / "shuffy.toml").unlink()
        elif name == "rubbish":
            (place / "installed.json").write_text("[1")
        else:
            os.rename(store.root / "apps" / "test.other-id", store.root / "apps" / "test.wrong")
    (store.root / "apps" / "test.nowhere").symlink_to("../store/nowhere")
    (store.root / "apps" / "notes.txt").write_text("hello")
    assert [a.manifest.id for a in store.apps()] == ["test.good"]
    for name in ("test.no-toml", "test.rubbish", "test.wrong", "test.nowhere", "notes.txt"):
        assert name in caplog.text
    put(store, "2.0.0", app_id="test.rubbish")      # installing again repairs it
    assert store.get("test.rubbish").manifest.version == "2.0.0"
    with store.changing():
        store.remove("test.no-toml")                # and a broken one can be removed


def test_no_right_to_write(store):
    put(store)
    before = sorted(store.root.rglob("*"))
    for folder in (store.root, store.root / "store", store.root / "apps"):
        folder.chmod(0o555)
    (store.root / "lock").chmod(0o444)
    try:
        with pytest.raises(PermissionError), store.changing():
            raise AssertionError("got in")
        assert sorted(store.root.rglob("*")) == before and len(store.apps()) == 1
    finally:
        for folder in (store.root, store.root / "store", store.root / "apps"):
            folder.chmod(0o755)


@pytest.mark.parametrize("app_id", ["..", "../store", "", ".", "/etc", "a/b"])
def test_ids_that_are_paths(store, app_id):
    put(store)
    assert store.get(app_id) is None
    with pytest.raises(KeyError), store.changing():
        store.remove(app_id)
    assert len(store.apps()) == 1


def test_where_apps_are_kept(monkeypatch, tmp_path):
    monkeypatch.setenv("SHUFFY_ROOT", str(tmp_path / "x"))
    assert default_root() == tmp_path / "x"
    monkeypatch.delenv("SHUFFY_ROOT")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(store_module, "DEVICE", tmp_path / "shuffy-device")
    assert default_root() == tmp_path / ".cache" / "shuffy-sim" / "installed"
    (tmp_path / "shuffy-device").write_text("")
    assert default_root() == Path("/var/lib/shuffy")


def test_json_says_where_it_came_from(store):
    place = put(store, source="catalog").manifest.folder.parent
    assert json.loads((place / "installed.json").read_text()) == {"source": "catalog"}
