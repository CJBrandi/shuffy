from shuffy import config, hw
from shuffy.app import App
from shuffy.power import Mode


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


class FakePins:
    def __init__(self, clock, presses):
        self.clock = clock
        self.presses = presses  # list of (start, end) times

    def button_pressed(self):
        return any(a <= self.clock.t < b for a, b in self.presses)


class FakeSurface:
    def __init__(self, fail=False):
        self.fail = fail
        self.frames = 0
        self.texts = []

    def clear(self):
        self.texts = []

    def text(self, x, y, s):
        self.texts.append(s)

    def rect(self, *a):
        pass

    def show(self):
        if self.fail:
            raise OSError("display gone")
        self.frames += 1


class FakeMpd:
    def __init__(self, log):
        self.log = log

    def set_volume(self, percent):
        self.log.append(("vol", percent))

    def shuffle_all(self):
        self.log.append("shuffle")

    def toggle_play(self):
        self.log.append("toggle")

    def next(self):
        self.log.append("next")

    def stop(self):
        self.log.append("stop")

    def close(self):
        self.log.append("close")

    def current_title(self):
        return "Song"

    def state(self):
        return "play"


def make_app(clock, *, presses, surface=None, encoder=None):
    pins = FakePins(clock, presses)
    mpd_log = []
    powered = []
    app = App(pins=pins,
              encoder=encoder or hw.NullEncoder(),
              surface=surface or FakeSurface(),
              mpd_factory=lambda: FakeMpd(mpd_log),
              poweroff=lambda: powered.append(True),
              clock=clock.now, sleep=clock.sleep, notify=lambda s: None)
    app.mpd_log = mpd_log
    app.powered = powered
    return app, pins


def test_start_play_and_power_off_with_the_knob():
    clock = Clock()
    app, pins = make_app(clock, presses=[(0.0, 1.0), (5.0, 5.2), (8.0, 10.5)])
    app.run()
    app.shutdown()
    assert app.mpd_log == [("vol", config.VOLUME_START), "shuffle", "toggle", "stop", "close"]      # volume first, then music
    assert app.off_reason == "button" and app.powered == [True]


def test_starts_playing_when_the_knob_was_let_go_during_boot():
    clock = Clock()
    app, pins = make_app(clock, presses=[])
    app.boot()
    assert app.controller.mode is Mode.PLAYER
    assert app.mpd_log == [("vol", config.VOLUME_START), "shuffle"]


def test_display_failure_does_not_stop_power_logic():
    clock = Clock()
    app, pins = make_app(clock, presses=[(12.0, 14.5)], surface=FakeSurface(fail=True))
    app.run()
    app.shutdown()
    assert app.powered == [True]


def test_missing_encoder_does_not_stop_power_logic():
    clock = Clock()
    app, pins = make_app(clock, presses=[(12.0, 14.5)],
                              encoder=hw.NullEncoder(), surface=hw.NullSurface())
    app.run()
    app.shutdown()
    assert app.powered == [True]


def test_turning_the_knob_changes_the_volume_within_its_limits():
    class Turns:
        left = [3, -100, 200]

        def drain(self):
            return self.left.pop(0) if self.left else 0

    clock = Clock()
    app, pins = make_app(clock, presses=[], encoder=Turns())
    app.boot()
    for _ in range(4):
        app.tick()
    assert [c[1] for c in app.mpd_log if c[0] == "vol"] == [config.VOLUME_START, config.VOLUME_START + 3 * config.VOLUME_STEP, 0, 100]


def test_shutdown_after_a_crash_does_not_power_off():
    clock = Clock()
    app, pins = make_app(clock, presses=[])
    app.boot()
    app.tick()
    app.shutdown()        # as after an exception in run()
    assert app.powered == [] and app.mpd_log[-2:] == ["stop", "close"]
