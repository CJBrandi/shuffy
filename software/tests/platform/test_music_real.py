"""The Music app with the real music and volume services. Only MPD and the sound card are pretend."""

import functools
import random

import pytest
from fakes import Card, FakeMPD
from helpers import Person

from shuffy.mpd import MPDClient
from shuffy.services.library import Song
from shuffy.services.music import MusicService
from shuffy.services.volume import CONTROLS, VolumeService, level

SONGS = [Song(f"{i:02}.mp3", f"Track {i:02}", "Ann" if i < 4 else "Bob", 300.0) for i in range(8)]


@pytest.fixture
def music(rig, tmp_path):
    made = []

    def go(songs=SONGS, playlists=None, up=True, **options):
        mpd, card = FakeMPD(songs, playlists or {}), Card()
        made.append(mpd)
        port = mpd.port
        if not up:
            mpd.stop()
        volume = VolumeService(run=card)
        service = MusicService(volume, start=lambda: None, connect=functools.partial(MPDClient, port=port),
                               rng=random.Random(3), again_s=0.2)
        p = Person(rig, tmp_path, "music", more=[volume, service], **options)
        p.mpd, p.card, p.port = mpd, card, port

        def again():
            p.mpd = FakeMPD(songs, playlists or {}, port=port)
            made.append(p.mpd)
        p.start_again = again
        if up:
            p.sees(chosen="Shuffle all")    # a click before the list is there goes nowhere
        return p
    yield go
    for mpd in made:
        if mpd.up:
            mpd.stop()


def test_play_pause_skip_and_volume(music):
    p = music()
    p.sees("Playlists", chosen="Shuffle all")
    p.choose("All songs")
    p.choose("Track 02")
    p.sees("playing", "Track 02", "Ann", "30%")
    p.click()
    p.sees("paused")
    assert p.mpd.state == "pause"
    p.click()
    p.sees("playing")
    p.push("double")
    p.sees("Track 03")
    p.push("triple")
    p.sees("Track 02")
    p.turn(3)
    p.sees("36%")
    assert p.card.controls == {CONTROLS["wired"]: level(36, "wired")}
    p.back()
    p.sees(chosen="Track 02")


def test_playlist_and_artist(music):
    p = music(playlists={"Mix": ["05.mp3", "gone.mp3", "01.mp3"]})
    p.choose("Playlists"), p.choose("Mix")
    p.sees("Track 05", "Track 01", chosen="Shuffle")
    p.choose("Track 01")
    p.sees("playing", "Track 01")
    assert p.mpd.queue == ["05.mp3", "01.mp3"]
    p.back(), p.back(), p.back()
    p.choose("Artists"), p.choose("Bob")
    p.sees("Track 04", chosen="Shuffle")


def test_the_end_of_the_list_and_again(music):
    p = music()
    p.choose("All songs"), p.choose("Track 07")
    p.sees("playing", "Track 07")
    p.push("double")
    p.sees("stopped", "Track 07")
    p.click()
    p.sees("playing", "Track 00")


def test_no_music(music):
    p = music(songs=[])
    p.click()
    p.sees("No music yet")
    p.click()
    p.sees(chosen="Shuffle all")


def test_no_player_and_then_there_is_one(music):
    p = music(up=False)
    p.sees("Music is not", "available")
    p.start_again()
    p.sees("Playlists", chosen="Shuffle all")


def test_the_player_dies_while_it_plays(music):
    p = music()
    p.click()
    p.sees("playing")
    p.mpd.stop()
    p.sees("Music is not", "available")
    p.start_again()
    p.sees("Playlists", chosen="Shuffle all")
    assert not p.now("Now playing")


def test_no_sound_means_not_playing(music):
    p = music()
    p.card.broken = "amixer"
    p.click()
    p.sees("No sound:")
    p.click()
    p.sees("Playlists")
    assert p.mpd.state != "play"
    p.card.broken = ""
    p.choose("Shuffle all")
    p.sees("playing")


def test_the_jack_does_not_answer(music):
    p = music()
    p.mpd.no_output = True
    p.click()
    p.sees("No sound:")
    p.click()
    p.sees("Playlists")
    assert p.mpd.state == "pause"


def test_pause_when_the_output_was_lost(music):
    p = music()
    p.click()
    p.sees("playing")
    p.click()
    p.sees("paused")
    p.mpd.no_output = True
    p.click()
    p.sees("No sound:")
    p.click()
    p.sees("paused")


def test_songs_that_are_copied_while_music_is_open(music):
    p = music(songs=[])
    p.sees(chosen="Shuffle all")
    p.mpd.songs = {s.file: s for s in SONGS}
    p.mpd.tell("database")
    p.r.run_for(0.2)
    p.choose("All songs")
    p.sees("Track 00")


def test_a_volume_that_cannot_be_changed_says_so_and_goes_on(music):
    p = music()
    p.choose("All songs"), p.choose("Track 02")
    p.sees("playing", "30%")
    p.card.broken = "amixer"
    p.turn(1)
    p.sees("can't change", "playing", "Track 02")
    p.past("can't change")              # it goes by itself, and the old value is the true one
    p.sees("30%", "playing")
    p.turn(1)
    p.sees("can't change")
    p.card.broken = ""
    p.turn(1)
    p.sees("32%")                       # at once, not after the note
    assert not p.now("can't change")
