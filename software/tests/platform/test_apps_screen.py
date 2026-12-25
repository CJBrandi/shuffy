"""The Apps screen as somebody uses it: only with the knob, and only by looking."""

import threading
import time

import pytest
from helpers import Person, write_app
from test_installer import SNAKE, Shop

from shuffy.core.app_service import AppService
from shuffy.core.command import CommandServer
from shuffy.core.services import ServiceError
from shuffy.manifest import load_manifest
from shuffy.store import find_apps


@pytest.fixture
def shop(tmp_path, web):
    return Shop(tmp_path, web)


@pytest.fixture
def start(rig, tmp_path, shop):
    """Opens Apps, after the test has prepared its app list and installed apps."""
    def go(*others):
        service = AppService(shop.new())
        p = Person(rig, tmp_path, "apps", *others, more=[service])
        fixed = list(p.r.core.apps)
        commands = CommandServer(tmp_path / "unused", p.r.core, p.r.runner,
                                 lambda: fixed + [a.manifest for a in shop.store.apps()])
        service.installer.changed = commands.tell
        p.r.core.set_apps(fixed + [a.manifest for a in shop.store.apps()])
        p.service = service
        return p
    return go


def gate(shop, path):
    """Downloads of this file stop in the middle until the event is set."""
    data, event = shop.web.pages[path], threading.Event()

    def slowly(request):
        request.send_response(200)
        request.send_header("Content-Length", str(len(data)))
        request.end_headers()
        request.wfile.write(data[:len(data) // 2])
        event.wait(10)
        request.wfile.write(data[len(data) // 2:])
    shop.web.pages[path] = slowly
    return event


def listed(shop, *args, **fields):
    shop.list_app(shop.app(*args, **fields))
    return f"/listed{shop.count}.zip"


# -- getting apps --------------------------------------------------------------------------
def test_install_with_the_knob_only(shop, start):
    listed(shop, permissions=["sound", "network"])
    listed(shop, app_id="io.x.zebra", name="Zebra")
    p = start()
    p.sees("Apps", chosen="Get apps")
    p.click()
    p.sees("Get apps", " Zebra", chosen=" Snake")
    p.click()
    p.sees("Snake", "About", chosen="Install 1.0.0")
    p.click()
    p.sees("It wants to:", "- play sounds", "- use the internet")
    p.click()
    p.sees("Install Snake?", chosen="No")
    p.turn(1), p.click()
    p.sees("Snake is installed.")
    assert shop.ids() == [(SNAKE, "1.0.0", "catalog")]
    p.click()
    p.sees(" Zebra", chosen="*Snake")
    p.push("home")
    assert [a.name for a in p.r.core.apps] == ["Apps", "Snake"]
    p.turn(1), p.click()
    p.r.until(lambda: p.r.core.last.id == SNAKE)


def test_no_is_no(shop, start):
    listed(shop)
    p = start()
    p.click(), p.sees(chosen=" Snake"), p.click(), p.sees(chosen="Install 1.0.0"), p.click()
    p.sees("Install Snake?")            # it wants nothing, so there is nothing to read first
    p.click()
    p.sees(chosen="Install 1.0.0")
    assert shop.ids() == []


def test_about_an_app(shop, start):
    folder = shop.app(permissions=["wifi"])
    shop.list_app(folder, summary="Eat and grow.", author="Someone")
    p = start()
    p.click(), p.sees(chosen=" Snake"), p.click(), p.choose("About")
    p.sees("Snake 1.0.0", "by Someone", "Eat and grow.")
    p.click()
    p.sees(chosen="About")
    p.back()
    p.sees(chosen=" Snake")
    p.back()
    p.sees(chosen="Get apps")
    p.back()
    p.r.until(lambda: p.r.core.front is None)


def test_empty_list_and_no_connection(shop, start):
    p = start()
    p.click()
    p.sees("No apps yet")
    p.click()
    p.sees(chosen="Get apps")
    (shop.tmp / "index.json").unlink()
    p.click()
    p.sees("The app list")
    p.back()
    p.sees(chosen="Get apps")


def test_app_for_a_newer_shuffy(shop, start):
    shop.list_app(shop.app(), api=2)
    p = start()
    p.click(), p.sees(chosen=" Snake"), p.click()
    p.sees(chosen="Needs a newer shuffy")
    p.click()
    p.sees(chosen="Needs a newer shuffy")


def test_list_changed_since_the_look(shop, start):
    listed(shop)
    p = start()
    p.click(), p.sees(chosen=" Snake"), p.click(), p.sees(chosen="Install 1.0.0"), p.click()
    p.sees("Install Snake?")
    p.service._entries[0] = p.service._entries[0].__class__(**{**vars(p.service._entries[0]), "version": "1.0.1"})
    p.turn(1), p.click()
    p.sees("The app list has", "changed.")
    assert shop.ids() == []


def test_leaving_during_an_install(shop, start):
    event = gate(shop, listed(shop))
    p = start()
    p.click(), p.sees(chosen=" Snake"), p.click(), p.sees(chosen="Install 1.0.0"), p.click()
    p.sees("Install Snake?")
    p.turn(1), p.click()
    p.sees("Snake", "Downloading 45%")
    p.back()
    p.r.until(lambda: p.r.core.front is None)
    p.open()
    p.sees("Snake", "Downloading 45%")
    assert shop.ids() == []
    event.set()
    p.sees("Snake is installed.")
    p.click()
    p.sees(chosen="Get apps")
    assert [v for _, v, _ in shop.ids()] == ["1.0.0"] and len(p.r.core.apps) == 2


def test_failed_download_says_why(shop, start):
    shop.web.pages.pop(listed(shop))
    p = start()
    p.click(), p.sees(chosen=" Snake"), p.click(), p.sees(chosen="Install 1.0.0"), p.click()
    p.sees("Install Snake?")
    p.turn(1), p.click()
    p.sees("There is nothing at")
    p.click()
    p.sees(chosen="Install 1.0.0")


def test_long_list(shop, start):
    for i in range(120):
        entry = {"id": f"io.x.a{i:03}", "name": f"App {i:03}", "version": "1.0.0", "summary": "", "author": "", "api": 1,
                 "url": "https://example.com/x", "size": 1, "sha256": "0" * 64, "permissions": []}
        shop.entries.append(entry)
    shop.list_entries()
    p = start()
    p.click()
    p.sees(chosen=" App 000")
    p.turn(119)
    p.sees(chosen=" App 119")
    p.turn(-50)
    p.sees(chosen=" App 069")
    p.click()
    p.sees("App 069", chosen="Install 1.0.0")


# -- installed apps and updates ------------------------------------------------------------------
def test_remove_with_and_without_data(shop, start):
    save = shop.data / SNAKE / "save.json"
    for delete in (False, True):
        shop.install(shop.app())
        save.parent.mkdir(parents=True, exist_ok=True)
        save.write_text("1")
        p = start()
        p.choose("Installed apps")
        p.sees("Installed apps", chosen="Snake")
        p.click(), p.choose("Remove")
        p.sees("Remove Snake?", chosen="No")
        p.turn(1), p.click()
        p.sees("Its saved data:", chosen="Keep")
        if delete:
            p.turn(1)
        p.click()
        p.sees("Snake is removed.")
        p.click()
        p.sees(chosen="Installed apps")
        assert shop.ids() == [] and save.exists() != delete and [a.name for a in p.r.core.apps] == ["Apps"]


def test_nothing_installed(start):
    p = start()
    p.choose("Installed apps")
    p.sees("No apps installed")
    p.click()
    p.sees(chosen="Installed apps")


def test_update_that_wants_more_asks(shop, start):
    listed(shop)
    shop.install("snake")
    listed(shop, "1.1.0", permissions=["wifi"])
    p = start()
    p.choose("Updates")
    p.sees("Updates", "Snake", "1.1.0", chosen="Update all")
    p.click()
    p.sees("Snake now also", "- change the Wi-Fi")
    p.click()
    p.sees("Update Snake?")
    p.click()
    p.sees("Nothing was updated")
    assert shop.ids()[0][1] == "1.0.0"
    p.click()
    p.choose("Updates")
    p.sees(chosen="Update all")
    p.click(), p.sees("- change the Wi-Fi"), p.click(), p.sees("Update Snake?"), p.turn(1), p.click()
    p.sees("1 app updated")
    assert shop.ids()[0][1] == "1.1.0"


def test_update_all_and_one_that_fails(shop, start):
    for name in ("one", "two", "three"):
        shop.install(shop.link(shop.app(app_id=f"io.{name}", name=name), f"/{name}.zip"))
    shop.link(shop.app("2.0.0", app_id="io.one", name="one"), "/one.zip")
    shop.link(shop.app("2.0.0", app_id="io.three", name="three"), "/three.zip")
    shop.web.pages.pop("/two.zip")
    p = start()
    p.choose("Updates")
    p.sees("two: There is nothing", "at this address")
    p.click()
    p.sees("one", "three", chosen="Update all")
    p.click()
    p.sees("2 apps updated")
    assert [(i, v) for i, v, _ in shop.ids()] == [("io.one", "2.0.0"), ("io.three", "2.0.0"), ("io.two", "1.0.0")]


def test_everything_is_up_to_date(shop, start):
    listed(shop)
    shop.install("snake")
    p = start()
    p.choose("Updates")
    p.sees("Everything is up")
    p.click()
    p.sees(chosen="Updates")


def test_update_one_app(shop, start):
    listed(shop)
    shop.install("snake")
    p = start()
    p.choose("Installed apps"), p.sees(chosen="Snake"), p.click(), p.choose("Look for an update")
    p.sees("Everything is up")
    p.click()
    p.sees(chosen="Look for an update")
    listed(shop, "1.1.0")
    p.click()
    p.sees("1 app updated")
    assert shop.ids()[0][1] == "1.1.0"


# -- when things meet --------------------------------------------------------------------------------
def test_command_and_screen_at_once(shop, start):
    listed(shop)
    p = start()
    p.click(), p.sees(chosen=" Snake"), p.click(), p.sees(chosen="Install 1.0.0"), p.click()
    p.sees("Install Snake?")
    with shop.store.changing():
        p.turn(1), p.click()
        p.sees("Another install is")
    p.click()
    p.sees(chosen="Install 1.0.0")


def test_ordinary_app_cannot_install(shop, start, tmp_path):
    shop.install(shop.app())
    sly = write_app(tmp_path / "sly", """
from shuffy import App
app = App()
for do in ("apps.watch", "apps.installed", "apps.catalog", "apps.updates", "apps.look", "apps.install", "apps.remove"):
    app.request(do, {"id": "io.github.someone.snake", "data": True, "first": 0, "version": "1.0.0"},
                lambda r, do=do: print("DONE", do, flush=True), lambda e, do=do: print(do, e, flush=True))
app.run()
""", name="Sly", app_id="test.sly")
    p = start(sly)
    p.r.core.launch("test.sly")
    p.r.until(lambda: sum("own apps" in line for line in p.r.runner.log()) == 7)
    assert "DONE" not in "".join(p.r.runner.log()) and len(shop.ids()) == 1


def test_power_off_during_an_install(shop, start):
    event = gate(shop, listed(shop))
    p = start()
    p.click(), p.sees(chosen=" Snake"), p.click(), p.sees(chosen="Install 1.0.0"), p.click()
    p.sees("Install Snake?")
    p.turn(1), p.click()
    p.sees("Downloading 45%")
    begin = time.monotonic()
    p.r.controls.push("power_off")
    p.r.until(lambda: p.r.offs)
    assert time.monotonic() - begin < 3
    event.set()
    time.sleep(0.3)
    assert shop.ids() == []             # and not half of it


@pytest.mark.parametrize("name", ["W" * 20, "\u30b7\u30e3\u30c3\u30d5\u30a3\u30fc", "\u0417\u043c\u0435\u0439\u043a\u0430 \u00e9\u00fc", "\U0001f40d"])
def test_long_names_and_other_scripts(shop, start, name):
    listed(shop, name=name)
    p = start()
    p.click()
    if name.startswith("W"):
        p.sees(chosen=" " + name)
    p.past("Updates", "One moment"), p.click(), p.sees(chosen="Install 1.0.0"), p.click()
    p.sees("?", chosen="No")
    p.turn(1), p.click()
    p.sees("installed.")
    p.click(), p.past("installed."), p.back(), p.choose("Installed apps"), p.past("Updates", "One moment"), p.click(), p.sees("Remove")
    assert "Traceback" not in "".join(p.r.runner.log())


def test_wrong_arguments(shop):
    service = AppService(shop.new())
    from shuffy.core.services import ServiceError
    for do, call in service.calls.items():
        assert call.own
        if do == "updates":
            continue
        for args in ({}, {"id": 5}, {"id": "../x", "version": "1.0.0", "data": True}, {"first": "x"}, {"first": -1}):
            with pytest.raises(ServiceError):
                call.run(args)


def test_our_apps_are_found_with_it(shop):
    from helpers import APPS
    assert load_manifest(APPS / "apps").id == "shuffy.apps"
    assert "shuffy.apps" in [a.id for a in find_apps(APPS, shop.store)]


# -- findings of the review -------------------------------------------------------------------------
def test_backing_out_at_the_last_question_removes_nothing(shop, start):
    shop.install(shop.app())
    (shop.data / SNAKE).mkdir(parents=True)
    (shop.data / SNAKE / "save.json").write_text("1")
    p = start()
    p.choose("Installed apps"), p.sees(chosen="Snake"), p.click(), p.choose("Remove")
    p.sees("Remove Snake?"), p.turn(1), p.click()
    p.sees("Its saved data:")
    p.back()
    p.sees(chosen="Remove")
    assert len(shop.ids()) == 1


def test_leaving_during_update_all_updates_all(shop, start):
    for name in ("one", "two"):
        shop.install(shop.link(shop.app(app_id=f"io.{name}", name=name), f"/{name}.zip"))
        shop.link(shop.app("2.0.0", app_id=f"io.{name}", name=name), f"/{name}.zip")
    p = start()
    p.choose("Updates")
    p.sees(chosen="Update all")
    with shop.installer_slowed() as go_on:
        p.click()
        p.sees("one", "Installing")
        p.back()
        p.r.until(lambda: p.r.core.front is None)
        go_on.set()
        p.r.until(lambda: [v for _, v, _ in shop.ids()] == ["2.0.0", "2.0.0"])


def test_going_back_to_an_older_version_is_said(shop, start):
    shop.list_app(shop.app("1.2.0"))
    shop.install("snake")
    listed(shop, "1.0.0")
    p = start()
    p.click(), p.sees(chosen="*Snake"), p.click()
    p.sees(chosen="Go back to 1.0.0")
    p.click()
    p.sees("1.0.0 replaces 1.2.0", "Install Snake?")


def test_app_that_is_installed_from_elsewhere(shop, start):
    shop.install(shop.app())
    listed(shop, "2.0.0", permissions=["wifi"])
    p = start()
    p.click(), p.sees(chosen="*Snake"), p.click(), p.click()
    p.sees("from somewhere else.", "Remove it first.")
    assert not any("/listed" in path for path, _ in shop.web.asked)      # said before anything is downloaded


def test_what_another_app_saved_is_deleted_first(shop, start):
    shop.install(shop.app())
    save = shop.data / SNAKE / "save.json"
    save.parent.mkdir(parents=True)
    save.write_text("mine")
    shop.installer.remove(SNAKE, data=False)
    listed(shop)
    p = start()
    p.click(), p.sees(chosen=" Snake"), p.click(), p.sees(chosen="Install 1.0.0"), p.click()
    p.sees("saved by another", chosen="No")
    p.click()
    p.sees(chosen="Install 1.0.0")
    assert save.exists()
    p.click(), p.sees("saved by another"), p.turn(1), p.click()
    p.sees("Install Snake?"), p.turn(1), p.click()
    p.sees("Snake is installed.")
    assert not save.exists() and len(shop.ids()) == 1


def test_an_installer_that_does_not_answer(shop, rig, tmp_path):
    service = AppService(shop.new())
    def broken():
        raise ServiceError("No answer from inside")
    service.state = broken
    p = Person(rig, tmp_path, "apps", more=[service])
    p.sees("No answer from inside")
    p.click()
    p.r.until(lambda: p.r.core.front is None)      # to the menu, not to an empty screen


def test_an_installer_that_stops_working(shop, start):
    p = start()
    p.sees("Apps", chosen="Get apps")
    p.r.core._send({"type": "event", "name": "apps", "error": "No answer from inside"})
    p.sees("No answer from inside")
    p.click()
    p.r.until(lambda: p.r.core.front is None)
