"""Real ALSA and MPD. The loudness is measured, not read back."""

import shutil
import subprocess
import threading
import time
from array import array
from pathlib import Path

import pytest
from conftest import empty, run, until
from sound import RATE, loudest, tone

from shuffy.core.services import ServiceError
from shuffy.services.music import MusicService
from shuffy.services.volume import VolumeService

MUSIC = Path("/srv/music")


@pytest.fixture(scope="module", autouse=True)
def songs(card):
    empty(MUSIC)
    for n, seconds in (("a", 60), ("b", 60), ("c", 2.5), ("d", 60)):
        tone(MUSIC / "Ann" / f"{n}.wav", seconds)
    odd = MUSIC / "odd"
    odd.mkdir(exist_ok=True)
    for name in ('quo"te.wav', "back\\slash.wav", "さくら's.wav"):
        shutil.copy(MUSIC / "Ann" / "c.wav", odd / name)
    lists = MUSIC / "playlists"
    lists.mkdir(exist_ok=True)
    (lists / "Morning.m3u").write_text("Ann/b.wav\nnot/there.wav\nodd/さくら's.wav\n", encoding="utf-8")
    (lists / "Empty.m3u").write_text("")
    run("chmod", "-R", "a+rX", str(MUSIC))
    yield
    run("systemctl", "stop", "mpd", check=False)


@pytest.fixture
def volume():
    return VolumeService()


@pytest.fixture
def music(volume):
    service = MusicService(volume)
    yield service
    service.close()


def do(service, call, **args):
    return service.calls[call].run(args)


def test_the_very_first_sound_is_not_too_loud(card):
    """ALSA makes its control at the maximum."""
    run("alsactl", "clean", card)       # of the tests before
    assert "Shuffy Playback Volume" not in run("amixer", "-c", card, "controls")
    recorder = subprocess.Popen(["arecord", "-q", "-D", "hw:sndrpihifiberry,1,0", "-f", "S32_LE", "-r", str(RATE), "-c", "2", "-t", "raw",
                                 "-d", "4"], stdout=subprocess.PIPE)
    time.sleep(0.3)
    volume = VolumeService()
    volume.prepare("wired")
    player = subprocess.Popen(["aplay", "-q", "-d", "2", str(MUSIC / "Ann/a.wav")])
    out, _ = recorder.communicate(timeout=15)
    player.wait(10)
    peak = max(map(abs, array("i", out)))
    assert 0 < peak < 2**31 * 10 ** (-33.5 / 20)    # 30 % is -31.3 dB, and music has -2.5 dB of that


@pytest.mark.parametrize("percent, db", [(100, -11.5), (50, -26.2), (30, -33.8), (10, -46.2), (2, -61.3), (0, None)])
def test_loudness(volume, percent, db):
    volume.prepare("wired")
    do(volume, "change", steps=(percent - 30) // 2)
    assert volume.state()["percent"] == percent
    player = subprocess.Popen(["aplay", "-q", "-D", "shuffy", str(MUSIC / "Ann/a.wav")])
    try:
        time.sleep(0.4)
        found = loudest(0.3)
    finally:
        player.kill(), player.wait()
    assert found is None if db is None else abs(found - db) < 0.3


def test_both_ways_to_the_jack_at_once_stay_below_the_limit(volume):
    """Music and the one other sound there can be, both as loud as a file can be."""
    volume.prepare("wired")
    do(volume, "change", steps=50)
    players = [subprocess.Popen(["aplay", "-q", "-D", device, str(MUSIC / "Ann/a.wav")]) for device in ("shuffy", "shuffy_app")]
    try:
        time.sleep(0.5)
        assert -9.6 < loudest(0.5) <= -8.8
    finally:
        for p in players:
            p.kill(), p.wait()


def test_music(music, volume):
    page = until(lambda: (p := do(music, "list", what="songs"))["total"] == 7 and p)
    names = [i["text"] for i in page["items"]]
    assert {"a", "b", "c", "d", 'quo"te', "back\\slash", "さくら's"} == set(names)
    assert [i["text"] for i in do(music, "list", what="playlists")["items"]] == ["Empty", "Morning"]
    do(music, "play", what="songs", id=None, at=names.index("a"))
    state = music.state()
    assert state["title"] == "a" and state["playing"] and state["duration"] == 60.0
    assert abs(loudest(0.3) - -33.8) < 0.3          # MPD itself does nothing to the loudness
    do(music, "toggle")
    assert not music.state()["playing"]
    before = music.state()["elapsed"]
    time.sleep(0.5)
    assert music.state()["elapsed"] == before
    do(music, "toggle"), do(music, "next")
    assert music.state()["title"] == names[names.index("a") + 1] and music.state()["playing"]
    do(music, "previous")
    assert music.state()["title"] == "a"


def test_a_song_ends_and_the_next_one_follows(music):
    told = []
    music.changed = lambda: told.append(music.state()["title"])
    names = [i["text"] for i in do(music, "list", what="songs")["items"]]
    do(music, "play", what="songs", at=names.index("c"))
    until(lambda: music.state()["title"] == names[names.index("c") + 1], 6)
    assert music.state()["playing"] and told[-1] == music.state()["title"]


def test_playlist_and_its_end(music):
    do(music, "play", what="playlist", id="Morning", at=1)
    assert music.state()["title"] == "さくら's"
    until(lambda: music.state()["ended"], 6)
    assert not music.state()["playing"]
    do(music, "toggle")
    assert music.state()["title"] == "b" and music.state()["playing"]
    with pytest.raises(ServiceError, match="This playlist is empty"):
        do(music, "play", what="playlist", id="Empty")


def test_new_and_deleted_songs(music):
    do(music, "list", what="songs")
    shutil.copy(MUSIC / "Ann/c.wav", MUSIC / "new.wav")
    until(lambda: "new" in [i["text"] for i in do(music, "list", what="songs")["items"]], 15)
    (MUSIC / "new.wav").unlink()
    until(lambda: "new" not in [i["text"] for i in do(music, "list", what="songs")["items"]], 15)


def test_mpd_is_killed_and_restarted(music):
    do(music, "play", what="songs")
    told = []
    def alive():
        try:
            return music.state() is not None
        except ServiceError:
            return False
    music.changed = lambda: told.append(alive())
    run("systemctl", "kill", "-s", "KILL", "mpd")
    until(lambda: False in told)
    until(alive, 15)
    until(lambda: not music.state()["playing"])         # after a start it never sounds by itself
    do(music, "play", what="songs", at=1)
    assert music.state()["playing"]


def test_shuffy_is_started_again_while_music_plays(music):
    do(music, "play", what="songs", at=0)
    again = MusicService(VolumeService())
    try:
        again.begin()
        until(lambda: not music.state()["playing"])
        time.sleep(0.5)
        assert loudest(0.3) is None and again.state()["title"] == music.state()["title"]
        do(again, "toggle")
        assert again.state()["playing"] and loudest(0.3) is not None
    finally:
        again.close()
    until(lambda: not music.state()["playing"])         # close() pauses


def test_the_volume_cannot_be_set(music, volume, monkeypatch):
    music.state()
    monkeypatch.setenv("PATH", "/nothing")
    volume._ready.clear()
    with pytest.raises(ServiceError, match="No sound"):
        do(music, "play", what="songs")
    monkeypatch.undo()
    assert loudest(0.2) is None


# -- sounds and files of apps --------------------------------------------------------------------------

def app_tone(volume, seconds=3.0):
    """What app.sound does: the service gives a pipe, the app writes as loud as a number can be."""
    from shuffy.services.sound import SoundService
    service = SoundService(volume)
    handle = service.calls["open"].run({"rate": RATE, "channels": 1})
    one = array("h", [32767 if i % 48 < 24 else -32767 for i in range(RATE)]).tobytes()

    def write():
        try:
            with open(handle.fd, "wb", buffering=0) as pipe:
                for _ in range(int(seconds)):
                    pipe.write(one)
        except OSError:
            pass
    threading.Thread(target=write, daemon=True).start()
    return service


def test_the_first_sound_of_an_app_is_not_too_loud(card):
    run("alsactl", "clean", card)
    assert "Shuffy Playback Volume" not in run("amixer", "-c", card, "controls")
    service = app_tone(VolumeService())
    try:
        time.sleep(0.5)
        assert -46 < loudest(0.3) < -42
    finally:
        service.app_gone()


@pytest.mark.parametrize("percent, db", [(100, -21.0), (30, -43.3), (0, None)])
def test_loudness_of_an_app(volume, percent, db):
    volume.prepare("wired")
    do(volume, "change", steps=(percent - 30) // 2)
    service = app_tone(volume)
    try:
        time.sleep(0.5)
        found = loudest(0.3)
    finally:
        service.app_gone()
    assert found is None if db is None else abs(found - db) < 0.3


def test_music_and_the_most_app_sounds_stay_below_the_limit(music, volume):
    """At 100 %, all as loud as numbers can be. An app asks for more sounds than there may be, again and again."""
    from shuffy.services.sound import SoundService
    until(lambda: do(music, "list", what="songs")["total"] == 7)
    volume.prepare("wired")
    do(volume, "change", steps=50)
    do(music, "play", what="songs", at=0)
    service = SoundService(volume)
    square = array("h", [32767 if i % 48 < 24 else -32767 for i in range(RATE)]).tobytes()

    def write(fd):
        try:
            with open(fd, "wb", buffering=0) as pipe:
                for _ in range(8):
                    pipe.write(square)
        except OSError:
            pass
    found = []
    try:
        for _ in range(6):
            threading.Thread(target=write, args=(service.calls["open"].run({"rate": RATE, "channels": 1}).fd,), daemon=True).start()
            found.append(loudest(0.15))
        found.append(loudest(1.0))
        assert max(found) <= -8.8, found
        assert found[-1] > -10.5, found        # both are heard
        assert music.state()["playing"]
    finally:
        service.app_gone()


def test_quick_changes_stay_below_the_limit(music, volume):
    """At 100 %: the end of one song must not add up with the beginning of the next, while an app sounds as well."""
    until(lambda: do(music, "list", what="songs")["total"] == 7)
    volume.prepare("wired")
    do(volume, "change", steps=50)
    names = [i["text"] for i in do(music, "list", what="songs")["items"]]
    do(music, "play", what="songs", at=names.index("a"))
    service = app_tone(volume, 60)
    found = {}
    try:
        for name, calls in {"skip": ("next",), "back": ("previous",), "pause and on": ("toggle", "toggle")}.items():
            peaks = []
            for _ in range(6):
                do(music, "play", what="songs", at=names.index("a"))
                time.sleep(0.4)
                recorder = threading.Thread(target=lambda: peaks.append(loudest(1.0)))
                recorder.start()
                time.sleep(0.2)
                for call in calls:
                    do(music, call)
                recorder.join()
            found[name] = max(peaks)
        assert max(found.values()) <= -8.8, found
        assert min(found.values()) > -10.5, found       # both were heard
    finally:
        service.app_gone()


def test_a_song_saved_by_an_app_shows_up_in_music(music, tmp_path):
    from shuffy.files import Files
    until(lambda: do(music, "list", what="songs")["total"] == 7)
    files = Files(tmp_path, music=MUSIC, write=True)
    with files.open("music/Ann/zz new.wav", "wb") as f:
        f.write((MUSIC / "Ann" / "c.wav").read_bytes())
    try:
        until(lambda: do(music, "list", what="songs")["total"] == 8, 15)
    finally:
        (MUSIC / "Ann" / "zz new.wav").unlink()
