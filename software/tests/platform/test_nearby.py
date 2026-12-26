"""The Nearby app: what it remembers, and then the real app with pretend Wi-Fi."""

import sys
import threading

import pytest
from helpers import APPS, Person

sys.path.insert(0, str(APPS / "nearby"))
from radar import DETAIL_PAUSE_S, HISTORY, LIST_PAUSE_S, Radar  # noqa: E402

from shuffy.core.services import Call, ServiceError  # noqa: E402
from shuffy.manifest import load_manifest  # noqa: E402


def net(name, strength=3, **more):
    return {"id": name, "name": name, "strength": strength, "secure": True, "known": False,
            "connected": False, "supported": True, **more}


def test_only_the_wifi_permission():
    assert load_manifest(APPS / "nearby").permissions == ("wifi",)


# -- when to search ------------------------------------------------------------------------------

def test_one_search_at_a_time_however_long_it_takes():
    r = Radar()
    assert r.due(0)
    assert not r.due(1) and not r.due(1000)


def test_the_list_pauses_after_the_answer():
    r = Radar()
    r.due(0)
    r.found([net("a")], 8)
    assert not r.due(8 + LIST_PAUSE_S - 0.1)
    assert r.due(8 + LIST_PAUSE_S)


def test_one_network_is_looked_at_more_often():
    r = Radar()
    r.due(0)
    r.found([net("a")], 0)
    r.select()
    assert r.due(DETAIL_PAUSE_S)
    assert not r.due(DETAIL_PAUSE_S * 5)


def test_an_error_is_tried_again_after_a_pause():
    r = Radar()
    r.due(0)
    r.failed("Wi-Fi is off", 0)
    assert r.error == "Wi-Fi is off" and not r.due(1)
    assert r.due(LIST_PAUSE_S)
    r.found([], LIST_PAUSE_S)
    assert not r.error


# -- the list ------------------------------------------------------------------------------------

def radar(*networks):
    r = Radar()
    r.found(list(networks), 0)
    return r


def names(r):
    return [n["name"] for n in r.networks]


def test_strongest_first():
    assert names(radar(net("c", 1), net("b", 4), net("A", 4))) == ["A", "b", "c"]


def test_searching_until_the_first_answer():
    assert Radar().networks is None
    assert radar().networks == []


def test_selection_stays_on_the_same_network_when_the_list_changes():
    r = radar(net("a", 4), net("b", 3), net("c", 2))
    r.move(1)
    r.found([net("c", 4), net("new", 4), net("a", 3), net("b", 1)], 1)
    assert r.networks[r.at]["id"] == "b"


def test_selection_goes_to_a_neighbour_if_the_network_is_gone():
    r = radar(net("a", 4), net("b", 3), net("c", 2))
    r.move(2)
    r.found([net("a", 4), net("b", 3)], 1)
    assert r.networks[r.at]["id"] == "b"


def test_selection_survives_a_list_that_is_empty_for_a_moment():
    r = radar(net("a", 4), net("b", 3))
    r.move(1)
    r.found([], 1)
    r.move(1)
    r.select()
    assert r.shown is None
    r.found([net("a", 4), net("b", 3)], 2)
    assert r.networks[r.at]["id"] == "b"


def test_the_list_has_ends():
    r = radar(net("a"), net("b"))
    r.move(-5)
    assert r.at == 0
    r.move(5)
    assert r.at == 1


# -- one network ---------------------------------------------------------------------------------

def test_its_strength_is_followed():
    r = radar(net("a", 2), net("b", 1))
    r.select()
    r.found([net("a", 4)], 1)
    assert r.shown["strength"] == 4 and r.history == [2, 4] and r.in_range


def test_out_of_range_and_back():
    r = radar(net("a", 4), net("b", 3), net("c", 2))
    r.move(1)
    r.select()
    r.found([net("a", 4), net("c", 2)], 1)
    assert not r.in_range and r.shown["id"] == "b" and r.history == [3, 0]
    r.found([net("b", 1), net("a", 4)], 2)
    assert r.in_range and r.history == [3, 0, 1]
    assert r.back()
    assert r.shown is None and r.networks[r.at]["id"] == "b"


def test_back_from_a_network_that_is_gone():
    r = radar(net("a", 4), net("b", 3))
    r.move(1)
    r.select()
    r.found([net("a", 4)], 1)
    assert r.back()
    assert r.networks[r.at]["id"] == "a"


def test_old_readings_go():
    r = radar(net("a", 4))
    r.select()
    for i in range(HISTORY * 2):
        r.found([net("a", 1)], i)
    assert r.history == [1] * HISTORY


def test_turning_does_nothing_there_and_back_leaves_the_app_only_from_the_list():
    r = radar(net("a"), net("b"))
    r.select()
    r.move(1)
    assert r.shown["id"] == "a" and r.back() and r.at == 0
    assert not r.back()


def test_an_error_over_a_page_is_left_with_one_hold():
    r = radar(net("a"))
    r.select()
    r.failed("Wi-Fi is off", 1)
    assert not r.back()


def test_no_click_while_there_is_an_error():
    r = radar(net("a"))
    r.failed("No answer", 1)
    r.select()
    assert r.shown is None


# -- the app -------------------------------------------------------------------------------------

@pytest.fixture
def p(rig, tmp_path):
    p = Person(rig, tmp_path, "nearby")
    yield p
    for event in p.waits:
        event.set()


def again(p, **networks):
    """Leave the app and open it anew, with these networks (name=(strength, secure, supported))."""
    p.back()
    p.services["wifi"].NETWORKS = networks
    p.open()


def answers(p, scan):
    """From now on the Wi-Fi service answers a search like this."""
    p.services["wifi"].calls["scan"] = Call(scan)


def soon(p, *texts):
    """Like sees, but after the app has searched again."""
    p.r.until(lambda: all(p.now(t) for t in texts), 8)


def test_list_then_one_network(p):
    p.sees("Nearby", "Cafe", "|||", chosen="Home")
    p.turn(1)
    p.sees(chosen="Cafe")
    p.click()
    p.sees("Cafe", "Signal: good", "Open")
    p.back()
    p.sees("Home", chosen="Cafe")


def test_searching(p):
    p.back()
    event = threading.Event()
    p.waits.append(event)
    p.open()
    p.sees("Searching...")
    event.set()
    p.sees(chosen="Home")


def test_nothing_found(p):
    again(p)
    p.sees("No networks found")


def test_wifi_off(p):
    p.services["wifi"].calls["power"].run({"on": False})
    p.back()
    p.open()
    p.sees("Wi-Fi is off", "Settings")


def test_wifi_not_available(p):
    def scan(args):
        raise ServiceError("Wi-Fi is not\navailable")
    p.back()
    answers(p, scan)
    p.open()
    p.sees("Wi-Fi is not", "available")


def test_long_nameless_and_foreign_names(p):
    long = "The Longest Network Name Of All!"       # 32 characters, the most there is
    again(p, **{long: (4, True, True), " ": (1, True, True)})
    p.sees(chosen="The Longest Ne~")
    p.sees("(no name)")
    p.click()
    p.sees(long[:21], long[21:])


def test_goes_out_of_range_while_looked_at(p):
    p.click()
    p.sees("Home", "Signal: very good", "Password")
    p.services["wifi"].NETWORKS = {"Cafe": (3, False, True)}
    soon(p, "Home", "Out of range")
    p.services["wifi"].NETWORKS = {"Home": (1, True, True)}
    soon(p, "Signal: weak")


def test_a_network_that_cannot_be_joined_says_so(p):
    p.turn(2)
    p.sees(chosen="School")
    p.click()
    p.sees("School", "shuffy cannot join it")
