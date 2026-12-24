"""The power rules, each checked against the real App with fake parts."""

import pathlib
import signal
import subprocess

from shuffy import app as app_module
from shuffy import config, hw
from shuffy.power import Mode
from test_app import Clock, FakeMpd, FakePins, FakeSurface, make_app

ROOT = pathlib.Path(__file__).resolve().parent.parent


def run_for(app, clock, seconds):
    end = clock.t + seconds
    while clock.t < end and app.off_reason is None:
        app.tick()
        clock.sleep(config.TICK_S)


def booted(presses=(), **kw):
    clock = Clock()
    app, pins = make_app(clock, presses=list(presses), **kw)
    app.boot()
    return clock, app, pins


def boom(*args, **kwargs):
    raise OSError("broken part")


# -- start -------------------------------------------------------------------
def test_releasing_the_start_hold_does_not_pause():
    clock, app, pins = booted(presses=[(0.0, 0.8)])
    run_for(app, clock, 3.0)
    assert app.mpd_log == [("vol", config.VOLUME_START), "shuffle"]
    assert app.off_reason is None


def test_the_start_hold_never_powers_off():
    clock, app, *_ = booted(presses=[(0.0, 8.0)])
    run_for(app, clock, 10.0)
    assert app.off_reason is None


# -- broken parts ------------------------------------------------------------
def test_display_that_cannot_draw_is_not_fatal():
    surface = FakeSurface()
    surface.text = boom
    clock, app, *_ = booted(presses=[(5.0, 7.5)], surface=surface)
    run_for(app, clock, 9.0)
    assert app.off_reason == "button"


def test_turning_the_knob_without_mpd_is_kept_for_later():
    clock = Clock()

    class Turn:
        left = [5]

        def drain(self):
            return self.left.pop() if self.left else 0

    app, pins = make_app(clock, presses=[(3.0, 3.2)], encoder=Turn())
    working = app.mpd_factory
    app.mpd_factory = boom
    app.boot()
    run_for(app, clock, 2.0)
    app.mpd_factory = working
    run_for(app, clock, 2.0)
    assert app.mpd_log[0] == ("vol", config.VOLUME_START + 5 * config.VOLUME_STEP)


def test_mpd_failure_is_not_fatal_and_a_click_connects_and_plays():
    clock = Clock()
    app, pins = make_app(clock, presses=[(0.0, 0.5), (3.0, 3.2)])
    working = app.mpd_factory
    app.mpd_factory = boom
    app.boot()
    run_for(app, clock, 2.0)
    assert app.mpd is None and app.controller.mode is Mode.PLAYER
    app.mpd_factory = working
    run_for(app, clock, 2.0)
    assert app.mpd_log == [("vol", config.VOLUME_START), "shuffle"]


def test_broken_mpd_connection_is_replaced():
    clock, app, *_ = booted(presses=[(0.0, 0.5), (3.0, 3.2), (6.0, 6.2)])
    run_for(app, clock, 2.0)
    app.mpd.toggle_play = boom
    app.mpd.current_title = lambda: "Song"
    run_for(app, clock, 6.0)
    assert app.mpd_log[-1] == "toggle"


def test_player_screen_shows_the_real_mpd_state():
    surface = FakeSurface()
    clock, app, *_ = booted(presses=[(0.0, 0.5)], surface=surface)
    run_for(app, clock, 1.0)
    assert "playing" in surface.texts
    app.mpd.state = lambda: "pause"
    run_for(app, clock, 2.5)
    assert "paused" in surface.texts


def test_main_runs_without_display_and_encoder(monkeypatch):
    seen = {}
    monkeypatch.setattr(hw, "OledSurface", boom)
    monkeypatch.setattr(hw, "Encoder", boom)
    pins = FakePins(Clock(), [])
    pins.oled_pins = lambda: None
    monkeypatch.setattr(hw, "Pins", lambda: pins)
    monkeypatch.setattr(app_module.App, "run", lambda self: seen.update(app=self))
    monkeypatch.setattr(app_module.App, "shutdown", lambda self: None)
    old = signal.getsignal(signal.SIGTERM)
    try:
        app_module.main()
    finally:
        signal.signal(signal.SIGTERM, old)
    app = seen["app"]
    assert isinstance(app.surface, hw.NullSurface) and isinstance(app.encoder, hw.NullEncoder)
    app.boot()
    app.tick()


# -- exit --------------------------------------------------------------------
def test_a_crash_does_not_power_off():
    clock, app, pins = booted()
    pins.button_pressed = boom
    try:
        app.run()
    except OSError:
        pass
    app.shutdown()
    assert app.powered == []


def test_failed_poweroff_raises_so_systemd_restarts_the_app(monkeypatch):
    seen = {}
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: seen.update(cmd=cmd, **kw))
    hw.systemd_poweroff()
    assert seen == {"cmd": ["systemctl", "poweroff"], "check": True}


def test_service_never_stops_restarting():
    text = (ROOT / "etc/systemd/system/shuffy.service").read_text()
    unit = text.split("[Service]")[0]
    assert "\nStartLimitIntervalSec=0\n" in unit
    assert "Restart=on-failure" in text
