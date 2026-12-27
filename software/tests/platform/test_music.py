"""The Music app as somebody uses it: a real app and core, a pretend player."""

import random
import threading
import time

import pytest
from helpers import Person

from shuffy.core.controls import KnobControls
from shuffy.core.services import ServiceError
from shuffy.sim.pretend import Song, _library


@pytest.fixture
def music(rig, tmp_path):
    return lambda **options: Person(rig, tmp_path, "music", rng=random.Random(3), **options)


def few(n, playlists=None):
    return {"songs": [Song(f"{i:02}.mp3", f"Track {i:02}", "Ann" if i < 4 else "Bob", 30.0) for i in range(n)],
            "playlists": playlists or {}}


def test_opens_on_the_list_and_nothing_plays(music):
    p = music()
    p.sees("Playlists", "Artists", "All songs", chosen="Shuffle all")
    assert not p.state("music")["loaded"] and not p.now("Now playing")
    p.click()
    p.sees("playing", "30%")
    assert p.state("music")["playing"]


def test_clicks_do_what_was_asked(rig, tmp_path):
    knob = KnobControls(False, time.monotonic())
    p = Person(rig, tmp_path, "music", controls=knob, **few(8))
    def clicks(n):
        for _ in range(n):
            knob.button(True), p.r.run_for(0.04), knob.button(False), p.r.run_for(0.06)
        p.r.run_for(0.4)
    p.sees(chosen="Shuffle all")
    knob.turned(3), p.r.run_for(0.1), clicks(1)
    p.sees(chosen="Shuffle")
    knob.turned(3), p.r.run_for(0.1), clicks(1)
    p.sees("Track 02", "playing")
    clicks(1)
    p.sees("paused")
    clicks(1)
    p.sees("playing")
    clicks(2)
    p.sees("Track 03")
    clicks(3)
    p.sees("Track 02")


def test_now_playing_comes_first_when_a_song_is_loaded(music):
    p = music()
    p.click()
    p.sees("playing")
    p.click()
    p.sees("paused")
    title = p.state("music")["title"]
    p.push("home")
    p.r.until(lambda: not p.r.runner.running())
    p.open()
    p.sees("Shuffle all", chosen="Now playing")
    p.click()
    p.sees("paused", title[:21])


def test_plays_on_after_leaving(music):
    p = music()
    p.click()
    p.sees("playing")
    p.back(), p.back()
    p.r.until(lambda: p.r.core.front is None)
    p.r.until(lambda: not p.r.runner.running())
    assert p.state("music")["playing"] and p.r.core.menu.notice == ""


def test_three_seconds_goes_straight_to_the_menu(music):
    p = music(**few(8))
    p.choose("All songs"), p.choose("Track 03")
    p.sees("playing")
    p.push("home")
    assert p.r.core.front is None and p.state("music")["playing"]


def test_playlist(music):
    p = music(**few(12, {"Mix": ["06.mp3", "01.mp3", "03.mp3"], "Empty": []}))
    p.choose("Playlists")
    p.sees("Playlists", "Mix", chosen="Empty")
    p.click()
    p.sees("This playlist is", "empty")
    p.click()
    p.choose("Mix")
    p.sees("Track 06", "Track 01", "Track 03", chosen="Shuffle")
    p.choose("Track 01")
    p.sees("Track 01", "playing")
    p.push("double")
    p.sees("Track 03")
    p.push("double")
    p.sees("stopped")
    p.click()
    p.sees("Track 06", "playing")


def test_artist(music):
    p = music(**few(8))
    p.choose("Artists")
    p.sees("Bob", chosen="Ann")
    p.choose("Bob")
    p.sees("Bob", "Track 04", chosen="Shuffle")
    p.click()
    p.sees("playing", "Bob")
    seen = {p.state("music")["title"]}
    for _ in range(3):
        p.push("double")
        seen.add(p.state("music")["title"])
    assert seen == {f"Track {i:02}" for i in range(4, 8)}


def test_letters_only_for_long_lists(music):
    p = music()
    p.choose("Artists")
    p.sees("Blue Harbour", chosen="Ada Bright")            # 13 rows need no letters
    p.back()
    p.sees(chosen="Artists")
    p.choose("All songs")
    p.sees("B ", chosen="A ")
    assert not p.now("Shuffle")
    p.choose("M ")
    titles = sorted(s.text for s in _library()[0] if s.text[0] == "M")
    p.sees(chosen=titles[0])
    p.back()
    p.sees(chosen="M ")
    p.back()
    p.sees(chosen="All songs")


def test_back_goes_up_one_level_to_the_same_row(music):
    p = music(**few(12))
    p.choose("Artists"), p.choose("Bob"), p.choose("Track 06")
    p.sees("playing")
    p.back()
    p.sees(chosen="Track 06")
    p.back()
    p.sees(chosen="Bob")
    p.back()
    p.sees("Now playing", chosen="Artists")
    p.back()
    p.r.until(lambda: p.r.core.front is None)


def test_back_from_now_playing_leads_to_the_first_list(music):
    p = music(**few(8))
    p.click()
    p.sees("playing")
    p.back()
    p.sees(chosen="Shuffle all")
    p.turn(-9)
    p.click()
    p.sees("playing")
    p.back()
    p.sees(chosen="Now playing")


def test_fast_spin_reaches_the_volume(music):
    p = music(**few(8))
    p.click()
    p.sees("30%")
    for _ in range(100):
        p.r.controls.push("move")
        p.r.core.step(0)
    p.sees("100%")
    p.r.run_for(0.5)
    p.turn(-3)
    p.sees("94%")
    p.services["volume"].use("bluetooth")
    p.sees("BT 20%")


def test_the_lists_do_not_change_the_volume(music):
    p = music()
    p.turn(2)
    assert p.state("volume")["percent"] == 30


@pytest.mark.parametrize("song, shown", [
    (Song("a/b/tape 7.wav", "", "", None), ["tape 7", "Unknown artist", "0:0"]),
    (Song("x.mp3", "さくら", "Émile Noir", 25.0), ["???", "Émile Noir", "0:25"]),
    (Song("x.mp3", "A Song With A Rather Long Title That Goes On And On", "The Extraordinarily Long Orchestra", 3725.0),
     ["A Song With A Rather", "Long Title That Goes~", "The Extraordinarily ~", "62:05"]),
    (Song("x.mp3", "   ", " ", 9.0), ["Unknown song", "Unknown artist"]),
    (Song("x.mp3", "X" * 80, "Y", 0.0), ["X" * 21]),
])
def test_awkward_songs(music, song, shown):
    p = music(songs=[song], playlists={})
    p.click()
    p.sees(*shown)
    assert p.r.core.front is not None


def test_no_songs_and_no_playlists(music):
    p = music(songs=[], playlists={})
    p.click()
    p.sees("No music yet", "Copy songs")
    p.click()
    for row, text in (("Playlists", "No playlists yet"), ("Artists", "No music yet"), ("All songs", "No music yet")):
        p.choose(row)
        p.sees(text)
        p.click()
        p.sees(chosen=row)


def test_the_time_moves_on_only_while_playing(music):
    p = music(**few(2))
    p.click()
    p.sees("0:01"), p.sees("0:02")
    p.click()
    p.sees("paused")
    before = p.r.shown[-1]
    p.r.run_for(1.3)
    assert p.r.shown[-1] == before


def test_a_thousand_songs(music):
    songs = [Song(f"{i}.mp3", f"{chr(65 + i % 26)} song {i:04}", f"Artist {i % 300:03}", 30.0) for i in range(5000)]
    p = music(songs=songs, playlists={})
    p.choose("All songs"), p.choose("C ")
    p.sees(chosen="C song 0002")
    p.turn(2500)
    p.r.run_for(0.3)
    assert not p.now("...")
    p.click()
    p.sees("playing")
    p.back(), p.back(), p.back(), p.turn(-1)
    p.choose("Artists"), p.choose("A ")
    p.sees(chosen="Artist 000")


def test_a_page_that_failed_once_is_asked_again(music):
    songs = [Song(f"{i:03}.mp3", f"A{i:03}", "", 9.0) for i in range(45)] + [Song(f"b{i:03}.mp3", f"B{i:03}", "", 9.0) for i in range(60)]
    p = music(songs=songs, playlists={})
    service, failed = p.services["music"], []
    call = service.calls["list"]
    def once(args):
        if args["first"] == 50 and not failed:
            failed.append(1)
            raise ServiceError("No answer")
        return call.run(args)
    service.calls["list"] = call._replace(run=once)
    p.choose("All songs"), p.choose("A ")
    p.turn(55)
    p.sees("No answer")
    p.click(), p.turn(1)
    p.sees(chosen="B011")


# -- when something is slow, broken or gone ---------------------------------------------------

def test_a_player_that_does_not_answer(music):
    p = music(broken=["music"])
    p.sees("No answer from inside")
    p.click()
    p.r.until(lambda: p.r.core.front is None)      # to the menu, not to an empty screen


def test_a_player_that_answers_again(music):
    p = music(broken=["music"])
    p.sees("No answer from inside")
    p.mend()
    p.sees(chosen="Shuffle all")


def test_without_a_volume_music_still_plays(music):
    p = music(broken=["volume"])
    p.sees(chosen="Shuffle all")
    p.click()
    p.sees("playing")
    p.turn(1)
    assert not p.now("%") and not p.now("No answer from inside")


def test_a_slow_player_says_so(rig, tmp_path, music):
    p = music(slow=["music"])
    p.sees("Music", "One moment...")
    p.go.set()
    p.sees(chosen="Shuffle all")


def test_a_player_that_lost_its_songs(music):
    """It was started again, for example."""
    p = music(**few(3))
    p.click()
    p.sees("playing")
    player = p.services["music"]
    with player._changing:
        player._queue, player._at, player._playing_since = [], 0, None
    player.changed()
    p.sees("Playlists", chosen="Shuffle all")
    assert not p.now("Now playing")


def test_now_playing_after_the_songs_are_lost(music):
    p = music(**few(3))
    p.click()
    p.sees("playing")
    p.back()
    p.choose("Now playing")
    p.back()
    p.sees(chosen="Now playing")
    player = p.services["music"]
    with player._changing:
        player._queue, player._at, player._playing_since = [], 0, None
    player.changed()
    p.r.run_for(0.1)
    p.click()
    p.sees(chosen="Shuffle all")


def test_losing_the_songs_does_not_disturb_somebody_in_a_list(music):
    p = music(**few(3, {"Mix": ["00.mp3"]}))
    p.click()
    p.sees("playing")
    p.back()
    p.choose("Playlists")
    p.sees(chosen="Mix")
    player = p.services["music"]
    with player._changing:
        player._queue, player._at, player._playing_since = [], 0, None
    player.changed()
    p.r.run_for(0.2)
    p.sees(chosen="Mix")


@pytest.mark.parametrize("where", ["playing", "list"])
def test_a_player_that_stops_working(music, where):
    p = music(**few(3))
    p.click()
    p.sees("playing")
    if where == "list":
        p.back()
        p.sees(chosen="Shuffle all")
    p.breaks("music")
    p.sees("No answer from inside")
    p.mend()
    p.sees("Playlists", chosen="Now playing")
    p.breaks("music")
    p.sees("No answer from inside")
    p.click()
    p.r.until(lambda: p.r.core.front is None)


def test_a_volume_that_stops_working(music):
    p = music(**few(3))
    p.click()
    p.sees("playing", "30%")
    p.breaks("volume")
    p.past("30%")
    p.sees("playing")
    p.mend()
    p.sees("30%")


def test_last_track_still_plays_after_an_earlier_one_disappears(music):
    p = music(**few(3))
    p.choose("All songs")
    p.sees("Track 02")
    p.services["music"].library.songs.pop(0)
    p.choose("Track 02")
    p.sees("playing", "Track 02")


@pytest.mark.parametrize("remaining", [0, 50, 52])
def test_playlist_shrinks_while_scrolling(music, remaining):
    p = music(**few(55, {"Mix": [f"{i:02}.mp3" for i in range(55)]}))
    p.choose("Playlists"), p.choose("Mix")
    p.sees("Track 00")
    del p.services["music"].library.playlists["Mix"][remaining:]
    p.turn(55)
    if not remaining:
        p.sees("This playlist is")
        return
    last = f"Track {remaining - 1:02}"
    p.sees(chosen=last)
    p.click()
    p.sees("playing", last)


def test_late_page_error_does_not_cover_the_previous_screen(music):
    p = music(**few(55))
    started, resume = threading.Event(), threading.Event()
    service = p.services["music"]
    call = service.calls["list"]

    def slow(args):
        if args["first"] == 50:
            started.set()
            resume.wait(5)
            raise ServiceError("No answer")
        return call.run(args)

    service.calls["list"] = call._replace(run=slow)
    p.choose("All songs"), p.choose("T ")
    p.sees(chosen="Track 00")
    try:
        p.turn(55)
        p.r.until(started.is_set)
        p.back()
        p.sees("All songs", chosen="T ")
    finally:
        resume.set()
    p.r.until(lambda: p.r.core._open == 0)
    p.back()
    p.sees("Music", chosen="All songs")
