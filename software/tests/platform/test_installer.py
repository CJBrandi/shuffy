"""Look, install, update, remove. The commands around it are in test_commands.py."""

import contextlib
import hashlib
import io
import json
import threading
import zipfile
from pathlib import Path

import pytest
from helpers import make_wheel, write_app

from shuffy import fetch, installer as installer_module
from shuffy.fetch import FetchError
from shuffy.installer import Installer, InstallError, problem
from shuffy.manifest import load_manifest
from shuffy.package import PackageError, pack
from shuffy.store import Busy, Store


class Shop:
    """An installer, and folders, links and an app list to install from."""

    def __init__(self, tmp, web):
        self.tmp, self.web, self.count, self.entries = tmp, web, 0, []
        self.data = tmp / "data"
        write_app(tmp / "system" / "music", "", name="Music", app_id="shuffy.music")
        write_app(tmp / "system" / "breakout", "", name="Breakout", app_id="org.own.breakout")
        self.store = Store(tmp / "root")
        self.list_entries()
        self.installer = self.new()

    def new(self):
        return Installer(self.store, self.tmp / "system", self.data, catalog=str(self.tmp / "index.json"))

    def app(self, version="1.0.0", app_id="io.github.someone.snake", name="Snake", **fields) -> Path:
        self.count += 1
        folder = self.tmp / "made" / str(self.count)
        write_app(folder, f"print({version!r})", name=name, app_id=app_id)
        toml = folder / "shuffy.toml"
        toml.write_text(toml.read_text().replace('"1.0.0"', f'"{version}"')
                        + "".join(f"{k} = {json.dumps(v)}\n" for k, v in fields.items()))
        return folder

    def link(self, folder: Path, path="/snake.zip") -> str:
        self.web.pages[path] = pack(folder)
        return self.web.url + path

    def list_app(self, folder: Path, **changes):
        """Put it on the web server and into the app list."""
        m, path = load_manifest(folder), f"/listed{self.count}.zip"
        data = pack(folder)
        self.web.pages[path] = data
        entry = {"id": m.id, "name": m.name, "version": m.version, "summary": "", "author": "", "api": 1,
                 "url": self.web.url + path, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                 "permissions": list(m.permissions)}
        self.entries = [e for e in self.entries if e["id"] != m.id] + [{**entry, **changes}]
        self.list_entries()

    def list_entries(self):
        (self.tmp / "index.json").write_text(json.dumps({"version": 1, "apps": self.entries}))

    def install(self, what):
        return self.installer.install(self.installer.look(str(what)))

    def ids(self):
        return [(a.manifest.id, a.manifest.version, a.source) for a in self.installer.installed() if a.source != "system"]

    @contextlib.contextmanager
    def installer_slowed(self):
        """Every install waits, before the new version counts, until the event is set."""
        event, real = threading.Event(), Store.switch
        Store.switch = lambda *a: (event.wait(10), real(*a))[1]
        try:
            yield event
        finally:
            event.set()
            Store.switch = real

    def files(self):
        return sorted(p for p in (self.tmp / "root").rglob("*") if p.name != "lock")


@pytest.fixture
def shop(tmp_path, web):
    return Shop(tmp_path, web)


SNAKE = "io.github.someone.snake"


def test_install_from_folder_file_link_and_list(shop, tmp_path, monkeypatch):
    folder = shop.app()
    (tmp_path / "snake.zip").write_bytes(pack(folder))
    link = shop.link(folder)
    shop.list_app(folder)
    for what, source in [(folder, "file"), (tmp_path / "snake.zip", "file"), (link, link),
                         ("snake", "catalog"), ("SNAKE", "catalog"), (SNAKE, "catalog")]:
        app = shop.install(what)
        assert shop.ids() == [(SNAKE, "1.0.0", source)] and "1.0.0" in (app.manifest.folder / "main.py").read_text()
        shop.installer.remove(SNAKE, data=False)
        assert shop.ids() == []


def test_install_from_github(shop, monkeypatch):
    link = shop.link(shop.app())
    monkeypatch.setattr(installer_module, "github_zip", lambda what: link if what.startswith("github.com/") else None)
    assert shop.install("github.com/someone/snake").source == link


def test_shuffys_own_apps_are_in_the_list(shop):
    assert [(a.manifest.name, a.source) for a in shop.installer.installed()] == [
        ("Breakout", "system"), ("Music", "system")]


def test_look_changes_nothing(shop):
    offer = shop.installer.look(str(shop.app(permissions=["sound"])))
    assert (offer.manifest.id, offer.old, offer.new_permissions, offer.checked) == (SNAKE, None, ("sound",), False)
    assert shop.files() == [] and not (shop.tmp / "root").exists()
    place = offer.manifest.folder
    assert place.exists()
    del offer
    assert not place.exists()                       # what was downloaded goes away with the offer


def test_nothing_is_left_after_an_error(shop, tmp_path, monkeypatch):
    (tmp_path / "work").mkdir()
    monkeypatch.setattr(installer_module, "WORK", tmp_path / "work")
    link = shop.link(shop.app(app_id="shuffy.evil"))
    with pytest.raises(InstallError):
        shop.installer.look(link)
    (tmp_path / "bad.zip").write_text("no")
    with pytest.raises(PackageError):
        shop.installer.look(str(tmp_path / "bad.zip"))
    assert list((tmp_path / "work").iterdir()) == []


@pytest.mark.parametrize("app_id", ["shuffy.snake", "shuffy.music", "org.own.breakout"])
def test_reserved_ids_are_refused(shop, app_id):
    with pytest.raises(InstallError, match="belongs to shuffy"):
        shop.installer.look(str(shop.app(app_id=app_id)))


@pytest.mark.parametrize("wrong", [{"version": "1.0.1"}, {"permissions": []}, {"permissions": ["sound", "wifi"]},
                                   {"sha256": "0" * 64}, {"id": "io.other.snake"}])
def test_list_entry_must_match_the_app(shop, wrong):
    shop.list_app(shop.app(permissions=["sound"]), **wrong)
    with pytest.raises((InstallError, FetchError), match="app list"):
        shop.installer.look("snake")


def test_list_entry_for_a_newer_shuffy(shop):
    shop.list_app(shop.app(), api=2)
    with pytest.raises(InstallError, match="needs a newer shuffy"):
        shop.installer.look("snake")


def test_not_found(shop):
    for what in ("nothing", "", "a/b", "x" * 5000, "a\0b", "http://example.com/x"):
        with pytest.raises((InstallError, FetchError)) as caught:
            shop.installer.look(what)
        assert "\n" not in str(caught.value) and len(str(caught.value)) < 300


def test_two_apps_with_the_same_name(shop):
    shop.list_app(shop.app())
    shop.list_app(shop.app(app_id="org.other.snake"))
    with pytest.raises(InstallError, match=f"{SNAKE}.*org.other.snake"):
        shop.installer.look("Snake")
    assert shop.installer.look("org.other.snake").manifest.id == "org.other.snake"


def test_what_an_offer_says_about_the_old_version(shop):
    first = shop.install(shop.app("1.3.0", permissions=["sound"]))
    offer = shop.installer.look(str(shop.app("1.2.0", permissions=["sound", "wifi"])))
    assert offer.old == first and offer.new_permissions == ("wifi",) and not offer.takes_over
    assert shop.installer.look(shop.link(shop.app())).takes_over


def test_old_version_changed_since_the_look(shop):
    offer = shop.installer.look(str(shop.app("2.0.0")))
    shop.install(shop.app("1.0.0"))
    with pytest.raises(InstallError, match="try again"):
        shop.installer.install(offer)
    assert shop.ids()[0][1] == "1.0.0"


def test_packages_come_with_the_app(shop, tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "PIP_SOURCE", ("--no-index", "--find-links", str(tmp_path / "wheels")))
    make_wheel(tmp_path / "wheels", "tiny")
    app = shop.install(shop.app(requires=["tiny"]))
    assert (app.manifest.packages / "tiny.py").exists()
    with pytest.raises(FetchError, match="missingthing"):
        shop.install(shop.app("2.0.0", requires=["missingthing"]))
    assert shop.ids()[0][1] == "1.0.0"


# -- updates -----------------------------------------------------------------------------
def updates(shop):
    failed = []
    offers = shop.installer.updates(lambda app, exc: failed.append((app.manifest.id, problem(exc))))
    return [(o.manifest.id, o.manifest.version) for o in offers], failed


def test_update_compares_numbers(shop):
    shop.list_app(shop.app("1.9.0"))
    shop.install("snake")
    assert updates(shop) == ([], [])
    shop.list_app(shop.app("1.10.0"))
    assert updates(shop) == ([(SNAKE, "1.10.0")], [])
    shop.list_app(shop.app("1.8.9"))
    assert updates(shop) == ([], [])


def test_update_looks_only_where_the_app_came_from(shop):
    link = shop.link(shop.app("1.0.0"))
    shop.install(link)
    shop.install(shop.app("1.0.0", app_id="io.from.file"))
    shop.list_app(shop.app("9.0.0"))
    shop.list_app(shop.app("9.0.0", app_id="io.from.file"))
    assert updates(shop) == ([], [])
    shop.link(shop.app("1.0.1"))
    assert updates(shop) == ([(SNAKE, "1.0.1")], [])


def test_update_goes_on_after_a_failure(shop):
    for name in ("one", "two", "three", "four"):
        shop.install(shop.link(shop.app(app_id=f"io.{name}"), f"/{name}.zip"))
    shop.web.pages.pop("/one.zip")
    shop.link(shop.app("2.0.0", app_id="io.another"), "/two.zip")
    shop.link(shop.app("2.0.0", app_id="io.three"), "/three.zip")
    offers, failed = updates(shop)
    assert offers == [("io.three", "2.0.0")]
    assert [f[0] for f in failed] == ["io.one", "io.two"] and "io.another" in failed[1][1]


def test_update_of_an_app_that_left_the_list(shop):
    shop.list_app(shop.app())
    shop.install("snake")
    shop.entries = []
    shop.list_entries()
    offers, [(_, why)] = updates(shop)
    assert offers == [] and "no longer in the app list" in why


# -- removing ------------------------------------------------------------------------------
def test_data_survives_an_update_and_remove_asks(shop):
    app = shop.install(shop.app())
    save = shop.data / SNAKE / "save.json"
    save.parent.mkdir(parents=True)
    save.write_text("1")
    shop.install(shop.app("2.0.0"))
    assert save.exists() and not list((shop.tmp / "root").rglob("save.json"))
    shop.installer.remove(SNAKE, data=False)
    assert save.exists()
    shop.install(shop.app())
    shop.installer.remove(SNAKE, data=True)
    assert not save.parent.exists() and app is not None


def test_removed_app_ends_before_its_data_is_deleted(shop):
    shop.install(shop.app())
    save = shop.data / SNAKE / "save.json"
    save.parent.mkdir(parents=True)
    seen = []

    def changed():
        seen.append(shop.ids())
        save.write_text("saved while closing")
    shop.installer.changed = changed
    shop.installer.remove(SNAKE, data=True)
    assert seen == [[]] and not save.exists()


def test_changed_is_called_after_every_change(shop):
    seen = []
    shop.installer.changed = lambda: seen.append(shop.ids())
    shop.install(shop.app())
    shop.installer.remove(SNAKE, data=False)
    with contextlib.suppress(PackageError):
        shop.installer.look(str(shop.tmp))
    assert seen == [[(SNAKE, "1.0.0", "file")], []]


def test_own_apps_cannot_be_removed(shop):
    for app_id in ("shuffy.music", "org.own.breakout"):
        with pytest.raises(InstallError, match="belongs to shuffy"):
            shop.installer.remove(app_id, data=True)
    for app_id in ("io.not.there", "../../data", ""):
        with pytest.raises(InstallError, match="not installed"):
            shop.installer.remove(app_id, data=True)


def test_find(shop):
    app = shop.install(shop.app(name="Snake Deluxe"))
    for name in (SNAKE, "snake", "SNAKE", "snake deluxe"):
        assert shop.installer.find(name) == app
    assert shop.installer.find("music").source == "system"
    with pytest.raises(InstallError, match="not installed"):
        shop.installer.find("deluxe")


def test_every_problem_has_words():
    for exc, words in [(Busy("Another install is running"), "Another install"), (PermissionError(13, "no"), "sudo"),
                       (OSError(28, "No space left on device"), "The disk is full"), (InstallError("x"), "x"),
                       (OSError(5, "Input/output error"), "Input/output error")]:
        assert words in problem(exc) and "\n" not in problem(exc)


@pytest.mark.parametrize("what", ["snake-1.0.0.zip", "./snake", "made/snake", "~/snake"])
def test_missing_file_is_called_a_file(shop, what):
    with pytest.raises(InstallError, match="no file or folder"):
        shop.installer.look(what)


def test_app_list_that_is_not_there(shop, web):
    installer = Installer(shop.store, shop.tmp / "system", shop.data, catalog=web.url + "/index.json")
    with pytest.raises(FetchError, match="no app list"):
        installer.look("snake")


# -- what a removed app left ------------------------------------------------------------
def leave_a_save(shop, what):
    """Install, save something, remove, and keep what was saved."""
    shop.install(what)
    save = shop.data / SNAKE / "save.json"
    save.parent.mkdir(parents=True, exist_ok=True)
    save.write_text("mine")
    shop.installer.remove(SNAKE, data=False)
    return save


def test_app_from_elsewhere_does_not_get_what_a_removed_one_saved_unasked(shop):
    leave_a_save(shop, shop.app())
    link = shop.link(shop.app())
    offer = shop.installer.look(link)
    assert offer.old is None and offer.takes_over and offer.before == "file"
    assert not shop.installer.look(str(shop.app())).takes_over      # back again from the same place


def test_nothing_saved_means_nothing_to_take_over(shop):
    shop.install(shop.app())
    shop.installer.remove(SNAKE, data=False)
    assert not shop.installer.look(shop.link(shop.app())).takes_over
    save = leave_a_save(shop, shop.app())
    shop.installer.forget(SNAKE)
    assert not save.exists() and not shop.installer.look(shop.link(shop.app())).takes_over


def test_damaged_app_still_protects_what_it_saved(shop):
    app = shop.install(shop.app())
    (shop.data / SNAKE).mkdir(parents=True)
    (shop.data / SNAKE / "save.json").write_text("mine")
    (app.manifest.folder / "shuffy.toml").unlink()
    assert shop.installer.look(shop.link(shop.app())).takes_over


def test_only_left_data_can_be_forgotten(shop):
    shop.install(shop.app())
    with pytest.raises(InstallError, match="is installed"):
        shop.installer.forget(SNAKE)
    for app_id in ("../../data", "io.not.there", "", "shuffy.music"):
        with pytest.raises(InstallError):
            shop.installer.forget(app_id)


def test_what_was_saved_without_an_install_is_not_asked_about(shop):
    (shop.data / SNAKE).mkdir(parents=True)             # by `shuffy sim my-game`
    (shop.data / SNAKE / "save.json").write_text("1")
    assert not shop.installer.look(str(shop.app())).takes_over


# -- other findings of the review -------------------------------------------------------------
def test_disk_that_is_full_while_copying(shop, monkeypatch):
    offer = shop.installer.look(str(shop.app()))

    def full(*args, **options):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(installer_module.shutil, "copyfile", full)
    monkeypatch.setattr(installer_module.shutil, "copy2", full)
    with pytest.raises(OSError) as caught:
        shop.installer.install(offer)
    assert problem(caught.value) == "The disk is full" and shop.ids() == []


def test_installed_files_keep_their_rights(shop):
    folder = shop.app()
    (folder / "sub").mkdir()
    (folder / "sub" / "tool").write_text("#!/bin/sh")
    (folder / "sub" / "tool").chmod(0o755)
    place = shop.install(folder).manifest.folder
    assert (place / "sub" / "tool").stat().st_mode & 0o777 == 0o755
    assert (place / "main.py").stat().st_mode & 0o777 == 0o644 and (place / "sub").stat().st_mode & 0o777 == 0o755


def test_rubbish_at_one_address_does_not_stop_the_other_updates(shop):
    for name in ("one", "two"):
        shop.install(shop.link(shop.app(app_id=f"io.{name}"), f"/{name}.zip"))
    shop.link(shop.app("2.0.0", app_id="io.two"), "/two.zip")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("shuffy.toml", 'id = "io.one"\nname = "x"\nversion = "2.0.0"\napi = 1\nrun = "a\\u0000b"\n')
    shop.web.pages["/one.zip"] = out.getvalue()
    offers, failed = updates(shop)
    assert offers == [("io.two", "2.0.0")] and [f[0] for f in failed] == ["io.one"]


def test_name_must_be_the_one_in_the_list(shop):
    shop.list_app(shop.app(), name="Friendly")
    with pytest.raises(InstallError, match="app list"):
        shop.installer.look("friendly")


@pytest.mark.parametrize("installed", [True, False])
def test_saved_data_behind_a_link_is_deleted_too(shop, installed):
    """On the device systemd keeps it in /var/lib/private and makes a link."""
    app = shop.install(shop.app())
    behind = shop.tmp / "private" / app.manifest.id
    behind.mkdir(parents=True)
    (behind / "best.txt").write_text("7")
    shop.data.mkdir(exist_ok=True)
    (shop.data / app.manifest.id).symlink_to(behind)
    assert shop.installer.saved(app.manifest.id)
    if installed:
        shop.installer.remove(app.manifest.id, data=True)
    else:
        shop.installer.remove(app.manifest.id, data=False)
        assert (behind / "best.txt").exists()
        shop.installer.forget(app.manifest.id)
    assert not behind.exists() and not (shop.data / app.manifest.id).is_symlink()
