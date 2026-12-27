"""The Settings app as somebody uses it: a real app and core, pretend radios."""

import threading

import pytest
from helpers import APPS, Person, write_app

from shuffy.core.services import ServiceError
from shuffy.core.settings import Settings
from shuffy.manifest import load_manifest

PASSWORD = "shuffy123"


@pytest.fixture
def p(rig, tmp_path):
    p = Person(rig, tmp_path, "settings", load_manifest(APPS / "music"), write_app(tmp_path / "pong", "", name="Pong", app_id="test.pong"))
    p.sees("Settings", chosen="Bluetooth")
    yield p
    for event in p.waits:
        event.set()


def slow(p):
    """The next search or connection takes until this event is set."""
    event = threading.Event()
    p.waits.append(event)
    return event


# -- Wi-Fi ---------------------------------------------------------------------------------------

def join_home(p, password=PASSWORD):
    p.choose("Wi-Fi"), p.choose(" Home")
    p.sees("Password for Home")
    p.type(password)


def test_join_with_password(p):
    p.sees("not connected")
    join_home(p)
    p.sees("Connected to Home.")
    p.click()
    p.sees("Cafe (open)", chosen="*Home")
    p.back()
    p.sees(chosen="Wi-Fi")
    p.turn(1)
    p.sees("Home")
    assert p.state("wifi")["name"] == "Home" and PASSWORD not in "".join(p.r.runner.log())


def test_wrong_password_types_again(p, caplog):
    join_home(p, "shuffy12")
    p.sees("Wrong password")
    p.click()
    p.sees("Password for Home", "shuffy12")
    p.type("3")
    p.sees("Connected to Home.")
    assert "shuffy12" not in "".join(p.r.runner.log()) + caplog.text


def test_short_password_is_not_sent(p):
    join_home(p, "abc")
    p.sees("8 to 63")
    p.click()
    p.sees("Password for Home", "abc")
    for _ in range(4):
        p.back()
    p.sees("Cafe (open)", chosen=" Home")


def test_leaving_a_search_stays_left(p):
    search = slow(p)
    p.choose("Wi-Fi")
    p.sees("Searching...")
    p.click(), p.turn(1)
    p.sees("Searching...")
    p.back()
    p.sees(chosen="Wi-Fi")
    search.set()
    p.r.run_for(0.4)
    p.sees("Settings", chosen="Wi-Fi")


def test_leaving_a_connection_shows_how_it_ended(p):
    p.choose("Wi-Fi")
    p.sees(chosen=" Home")
    connection = slow(p)
    p.choose(" Cafe")
    p.sees("Connecting to Cafe...")
    p.back()
    p.sees(chosen=" Cafe (open)")
    connection.set()
    p.sees(chosen="*Cafe (open)")


def test_joining_another_network_asks_first(p):
    join_home(p)
    p.click()
    p.choose(" Cafe")
    p.sees("SSH", chosen="No")
    p.click()
    p.sees("*Home", chosen=" Cafe (open)")
    p.click(), p.turn(1), p.click()
    p.sees("Connected to Cafe.")
    p.click()
    p.sees(" Home", chosen="*Cafe (open)")


def test_known_network_needs_no_password_until_forgotten(p):
    join_home(p)
    p.click()
    p.choose(" Cafe"), p.turn(1), p.click(), p.click()
    p.turn(-1), p.click()
    p.sees("Home", "Forget", chosen="Connect")
    p.click(), p.turn(1), p.click()
    p.sees("Connected to Home.")
    p.click(), p.click()
    p.choose("Forget")
    p.sees("Forget Home?", chosen="No")
    p.turn(1), p.click()
    p.sees(chosen=" Home")
    p.click()
    p.sees("Password for Home")
    assert p.state("wifi")["name"] is None


def test_wifi_off_asks_first_and_on_again(p):
    p.choose("Wi-Fi"), p.choose("Turn Wi-Fi off")
    p.sees("SSH", chosen="No")
    p.click()
    p.sees(chosen="Turn Wi-Fi off")
    p.click(), p.turn(1), p.click()
    p.sees(chosen="Turn Wi-Fi on")
    assert not p.state("wifi")["on"]
    p.back()
    p.sees(chosen="Wi-Fi")
    p.turn(1)
    p.sees("off")
    p.turn(-1), p.click(), p.click()
    p.sees("Cafe (open)", chosen=" Home")
    assert p.state("wifi")["on"]


def test_unsupported_and_failing_networks(p):
    p.choose("Wi-Fi"), p.choose(" School")
    p.sees("cannot join")
    p.click()
    p.choose(" Far Away")
    p.type(PASSWORD)
    p.sees("No answer")
    p.click()
    p.sees(chosen=" Far Away")
    p.choose("Search again")
    p.sees(chosen=" Home")


# -- Bluetooth -------------------------------------------------------------------------------------

def test_pair_connect_disconnect_forget(p):
    p.choose("Bluetooth"), p.choose("Find headphones")
    p.sees("Pocket Buds", "Lost Buds", chosen="Big Cans")
    p.choose("Pocket Buds")
    p.sees("Sound now comes from", "Pocket Buds")
    assert p.state("volume") == {"percent": 20, "output": "bluetooth"}
    p.click()
    p.sees("Find headphones", chosen="*Pocket Buds")
    p.back()
    p.turn(1)
    p.sees("Pocket Buds", "20%")
    p.turn(-1), p.click(), p.click()
    p.sees("Forget", chosen="Disconnect")
    p.click()
    p.sees(chosen=" Pocket Buds")
    assert p.state("volume")["output"] == "wired"
    p.click()
    p.sees(chosen="Connect")
    p.click()
    p.sees("Sound now comes from")
    p.click(), p.click(), p.choose("Forget"), p.turn(1), p.click()
    p.sees(chosen="Find headphones")
    assert p.state("bluetooth")["name"] is None


def test_lost_headphones_give_a_message(p):
    p.choose("Bluetooth"), p.choose("Find headphones"), p.choose("Lost Buds")
    p.sees("No answer", "pairing mode")
    p.click()
    p.sees(chosen="Lost Buds")


def test_leaving_a_pairing_shows_how_it_ended(p):
    p.choose("Bluetooth"), p.choose("Find headphones")
    p.sees(chosen="Big Cans")
    pairing = slow(p)
    p.click()
    p.sees("Connecting to Big")
    p.back()
    p.sees(chosen="Find headphones")
    pairing.set()
    p.sees("*Big Cans")


def test_nothing_found(p):
    p.services["bluetooth"].DEVICES = {}
    p.choose("Bluetooth"), p.choose("Find headphones")
    p.sees("Nothing found", "pairing mode")


# -- the rest ----------------------------------------------------------------------------------------

def test_volume_page(p):
    p.choose("Volume")
    p.sees("Wired headphones")
    before = p.r.shown[-1]
    p.turn(5)
    p.r.until(lambda: p.state("volume")["percent"] == 40)
    assert p.r.shown[-1] != before
    p.back()
    p.sees(chosen="Volume")
    p.turn(1)
    p.sees("40%")
    p.turn(-1), p.click(), p.click()
    p.sees(chosen="Volume")


def test_start_app(p, tmp_path):
    p.choose("Start app")
    p.sees("Menu", "Pong", chosen="Music")
    assert not p.now("Settings")
    p.choose("Pong")
    p.sees(chosen="Start app")
    p.turn(1)
    p.sees("Pong")
    assert Settings(tmp_path / "device").start_app == "test.pong"
    p.turn(-1), p.click()
    p.sees(chosen="Pong")
    p.turn(-9), p.click()
    p.r.run_for(0.2)
    assert Settings(tmp_path / "device").start_app is None


def test_rename_shows_the_address_first(p, tmp_path):
    p.choose("Device name")
    p.sees("Device name", "shuffy")
    p.type("2go")
    p.sees("shuffy2go.local", chosen="No")
    p.click()
    p.sees("Device name", "shuffy2go")
    p.type("")
    p.turn(1), p.click()
    p.sees(chosen="Device name")
    p.turn(1)
    p.sees("shuffy2go")
    assert Settings(tmp_path / "device").device_name == "shuffy2go"


def test_name_without_anything_in_it_is_refused(p, tmp_path):
    p.choose("Device name")
    for _ in "shuffy":
        p.back()
    p.turn(10), p.click(), p.turn(3), p.click()     # a space, Done
    p.sees("needs at least")
    p.click()
    p.sees("Device name")
    p.back()
    p.sees(chosen="Device name")
    assert Settings(tmp_path / "device").device_name == "shuffy"


def test_about_and_update_check(p):
    asked = []
    call = p.services["system"].calls["check_update"]
    p.services["system"].calls["check_update"] = call._replace(run=lambda a: asked.append(1) or "All is new.")
    p.choose("About")
    p.sees("Address", "Version", chosen="Name")
    p.turn(1), p.click()
    p.sees("shuffy.local")
    p.click()
    assert not asked
    p.choose("Check for updates")
    p.sees("All is new.")
    p.click()
    p.sees(chosen="Check for updates")
    assert asked == [1]


def test_back_from_every_page_returns_to_its_row(p):
    for row in ("Bluetooth", "Wi-Fi", "Volume", "Start app", "About"):
        p.choose(row)
        p.r.run_for(0.2)
        p.back()
        p.sees(chosen=row)
    p.back()
    p.r.until(lambda: p.r.core.front is None)
    assert p.r.core.menu.notice == ""


def test_leaving_a_forget_or_a_connection_keeps_what_is_known_right(p):
    p.choose("Wi-Fi")
    p.sees(chosen=" Home")
    connection = slow(p)
    p.click(), p.type(PASSWORD)
    p.sees("Connecting to Home...")
    p.back()
    connection.set()
    p.sees(chosen="*Home")
    p.choose(" Cafe"), p.turn(1), p.click(), p.click()      # so that Home is known, not connected
    p.turn(-1), p.click()
    p.sees("Forget", chosen="Connect")
    p.back()
    hold = threading.Event()
    call = p.services["wifi"].calls["forget"]
    p.services["wifi"].calls["forget"] = call._replace(run=lambda a: (hold.wait(5), call.run(a))[1])
    p.click(), p.turn(1), p.click(), p.turn(1), p.click()
    p.sees("One moment...")
    p.back()
    hold.set()
    p.sees(chosen=" Home")
    p.click(), p.turn(1), p.click()                         # leaves Cafe
    p.sees("Password for Home")


# -- when a part of shuffy does not work --------------------------------------------------------

@pytest.mark.parametrize("name, row", [("bluetooth", "Bluetooth"), ("wifi", "Wi-Fi"), ("volume", "Volume"), ("system", "Device name")])
def test_one_broken_part_leaves_the_rest_usable(rig, tmp_path, name, row):
    p = Person(rig, tmp_path, "settings", broken=[name])
    p.sees("Settings")
    p._until(lambda: p.now("unavailable") or p.now("unavailable", True), "nothing is unavailable")
    p.choose(row)
    p.sees("No answer from inside")
    p.click()
    p.sees("Settings", chosen=row)
    p.mend()
    p.past("unavailable")
    p.click()
    p.past("Settings")


def test_everything_broken(rig, tmp_path):
    p = Person(rig, tmp_path, "settings", broken=["bluetooth", "wifi", "volume", "system"])
    p.sees("Settings", chosen="Bluetooth")
    p.choose("About")
    p.sees("No answer from inside")


def test_settings_that_are_slow_say_so(rig, tmp_path):
    p = Person(rig, tmp_path, "settings", slow=["wifi"])
    p.sees("Settings", "One moment...")
    p.go.set()
    p.sees(chosen="Bluetooth")


def test_no_networks_found(p):
    p.services["wifi"].NETWORKS = {}
    p.choose("Wi-Fi")
    p.sees("No networks found.")
    p.click()
    p.sees(chosen="Search again")


def test_volume_that_breaks_while_it_is_open(p):
    p.choose("Volume")
    p.sees("Wired headphones")
    p.services["volume"].state = p._no_answer
    p.turn(1)
    p.click()
    p.sees("Settings", chosen="Volume")


def test_a_part_that_stops_working_shows_in_the_list(p):
    p.breaks("wifi")
    p.sees("unavailable", chosen="Bluetooth")
    p.mend()
    p.sees("not connected")


@pytest.mark.parametrize("name, row, inside", [("bluetooth", "Bluetooth", "Find headphones"), ("wifi", "Wi-Fi", " Home"),
                                               ("volume", "Volume", "Wired headphones"), ("system", "About", "Address")])
def test_a_part_that_stops_working_while_its_page_is_open(p, name, row, inside):
    p.choose(row)
    p._until(lambda: p.now(inside) or p.now(inside, True), "the page is not open")
    p.breaks(name)
    p.sees("No answer from inside")
    p.click()
    p.sees("Settings", chosen=row)
    p.mend()
    p.past("unavailable")
    p.sees(chosen=row)


def test_another_part_that_stops_working_does_not_disturb(p):
    p.choose("Wi-Fi")
    p.sees(chosen=" Home")
    p.breaks("bluetooth")
    p.r.run_for(0.2)
    p.sees(chosen=" Home")
    p.back()
    p.sees("unavailable", chosen="Wi-Fi")


def test_wifi_that_stops_working_while_it_connects(p):
    connection = slow(p)
    p.choose("Wi-Fi")
    connection.set()
    p.choose(" Home")
    connection = slow(p)
    p.type(PASSWORD)
    p.sees("Connecting to Home...")
    p.breaks("wifi")
    p.sees("No answer from inside")
    connection.set()
    p.r.run_for(0.3)
    p.sees("No answer from inside")


def test_a_volume_that_cannot_be_changed_says_so(p):
    call = p.services["volume"].calls["change"]
    def broken(args):
        raise ServiceError("No sound")
    p.choose("Volume")
    p.sees("Wired headphones")
    p.services["volume"].calls["change"] = call._replace(run=broken)
    p.turn(1)
    p.sees("can't change")
    p.services["volume"].calls["change"] = call
    p.turn(1)
    p.sees("Wired headphones")
    assert p.state("volume")["percent"] == 32


def test_waiting_moves_but_does_not_draw_all_the_time(p):
    search = slow(p)
    p.choose("Wi-Fi")
    p.sees("Searching...")
    before = len(p.r.shown)
    p.r.run_for(1.5)
    pictures = p.r.shown[before:]
    assert 3 <= len(pictures) <= 8 and len(set(pictures)) >= 3
    search.set()
    p.sees(chosen=" Home")
    p.r.run_for(0.3)
    before = len(p.r.shown)
    p.r.run_for(0.8)
    assert len(p.r.shown) == before         # and a list stands still


# -- a fresh card, and hidden networks -----------------------------------------------------------------

def test_other_network(p):
    p.choose("Wi-Fi"), p.choose("Other network")
    p.sees("Network name")
    p.type("secretlab")
    p.sees("Password")
    p.type("shuffy12")
    p.sees("Wrong password")
    p.click()
    p.sees("shuffy12")
    p.type("3")
    p.sees("Connected to", "secretlab.")
    p.click()
    p.sees(chosen="*secretlab")
    assert p.state("wifi")["name"] == "secretlab"


def test_other_network_without_password_and_not_there(p):
    p.choose("Wi-Fi"), p.choose("Other network")
    p.type("quietcafe"), p.type("")
    p.sees("Connected to", "quietcafe.")
    p.click()
    p.choose("Other network")
    p.type("nowhere")
    p.sees("SSH", chosen="No")          # it would leave this one
    p.click()
    p.sees(chosen="Other network")


def test_other_network_that_does_not_answer(p):
    p.choose("Wi-Fi"), p.choose("Other network")
    p.type("secretla"), p.type(PASSWORD)
    p.sees("No answer", "Check the name")
    p.click()
    p.sees("Network name", "secretla")      # nothing has to be typed again
    p.type("b")
    p.sees("Password", PASSWORD)


def test_other_network_with_spaces_in_its_name(p):
    """They count, also in front and at the end."""
    p.services["wifi"].HIDDEN = {" my net ": (4, False, True)}
    p.choose("Wi-Fi"), p.choose("Other network")
    p.type(" my net "), p.type("")
    p.sees("Connected to")
    assert p.state("wifi")["name"] == " my net "


def test_other_network_without_a_name(p):
    p.choose("Wi-Fi"), p.choose("Other network")
    p.type("")
    p.sees(chosen="Other network")


def test_country_first_on_a_fresh_card(p):
    wifi = p.services["wifi"]
    wifi._country, wifi._on = None, False
    wifi.changed()
    p.choose("Wi-Fi")
    p.sees("Your country", chosen="A")
    p.back()
    p.sees(chosen="Wi-Fi")
    assert not p.state("wifi")["on"] and p.state("wifi")["country"] is None
    p.click()
    p.choose("G")
    p.choose("Germany")
    p.sees("Cafe (open)", chosen=" Home")
    assert p.state("wifi")["on"] and p.state("wifi")["country"] == "DE"
    p.back(), p.click()
    p.sees("Cafe (open)", chosen=" Home")       # not asked again


def test_headphone_actions_follow_the_connection(p):
    radio = p.services["bluetooth"]
    radio.calls["connect"].run({"id": "01"})
    p.choose("Bluetooth"), p.choose("*Pocket Buds")
    p.sees(chosen="Disconnect")
    radio.calls["connect"].run({"id": "02"})
    p.sees("Pocket Buds", chosen="Connect")
    p.back()
    p.sees("*Big Cans")


def test_about_tracks_wifi_loss_and_recovery(p):
    wifi = p.services["wifi"]
    wifi.calls["join"].run({"id": "Home", "password": PASSWORD})
    p.sees("Home")
    p.choose("About")
    p.sees("192.168.1.23")
    wifi.calls["power"].run({"on": False})
    p.sees("none")
    p.choose("IP")
    p.sees("IP:", "none")
    p.breaks("wifi")
    p.sees("unavailable")
    p.mend()
    wifi.calls["power"].run({"on": True})
    p.sees("192.168.1.23")
    p.click()
    p.sees(chosen="IP")
