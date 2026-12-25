"""Requests from an app to the core's services, and what comes back. Apps and the core are real."""

import threading
import time

import pytest
from helpers import RAW, write_app

from shuffy.core.services import Call, Service, ServiceError

HELLO = RAW + "import json\nsend(type='hello', api=1)\n"
SHOW = "for m in messages(): say(json.dumps(m, sort_keys=True))\n"


class Box(Service):
    """A service for tests. "slow" waits until it is let go."""

    def __init__(self, name="box", permission=None):
        super().__init__()
        self.name, self.permission = name, permission
        self.value, self.seen, self.closed = 0, [], False
        self.go = threading.Event()
        self.calls = {"echo": Call(lambda a: a), "slow": Call(self._slow), "fail": Call(self._fail),
                      "crash": Call(self._crash), "own": Call(lambda a: "secret", own=True),
                      "huge": Call(lambda a: "x" * 70000), "odd": Call(lambda a: {1, 2}),
                      "change": Call(self._change)}

    def _slow(self, args):
        self.seen.append("slow")
        self.go.wait(20)
        return "slow done"

    def _fail(self, args):
        raise ServiceError("No answer")

    def _crash(self, args):
        raise RuntimeError(f"bad {args}")

    def _change(self, args):
        self.seen.append(args["steps"])
        time.sleep(0.02)
        self.value += args["steps"]
        self.changed()
        return self.state()

    def state(self):
        return {"value": self.value}

    def close(self):
        self.closed = True


@pytest.fixture
def box():
    b = Box()
    yield b
    b.go.set()


def raw(rig, tmp_path, code, services, **options):
    r = rig(write_app(tmp_path / "a", HELLO + code), services=services, **options)
    r.core.launch("test.demo")
    return r


def lib(rig, tmp_path, code, services, **options):
    r = rig(write_app(tmp_path / "a", "from shuffy import App\napp = App()\n" + code + "\napp.run()\n"),
            services=services, **options)
    r.core.launch("test.demo")
    return r


def text(r):
    return "\n".join(r.runner.log())


# -- the messages ------------------------------------------------------------------------

def test_reply_and_error(rig, tmp_path, box):
    r = raw(rig, tmp_path, "send(type='request', id=1, do='box.echo', args={'a': 1})\n"
                           "send(type='request', id=2, do='box.fail')\n" + SHOW, [box])
    r.until(r.said('{"id": 1, "ok": true, "result": {"a": 1}, "type": "reply"}'))
    r.until(r.said('{"error": "No answer", "id": 2, "ok": false, "type": "reply"}'))


@pytest.mark.parametrize("what", ["id='x', do='box.echo'", "id=True, do='box.echo'", "do='box.echo'", "id=1",
                                  "id=1, do=5", "id=1, do='box.echo', args=[1]"])
def test_bad_requests_stop_the_app(rig, tmp_path, box, what):
    r = raw(rig, tmp_path, f"send(type='request', {what})\n" + SHOW, [box])
    r.until(lambda: r.core.front is None)
    assert "stopped" in r.core.menu.notice


@pytest.mark.parametrize("do", ["box.nothing", "nobody.echo", "box", ""])
def test_unknown_requests_are_answered(rig, tmp_path, box, do):
    r = raw(rig, tmp_path, f"send(type='request', id=1, do={do!r})\n" + SHOW, [box])
    r.until(lambda: '"ok": false' in text(r))
    assert r.core.front is not None


def test_permission_and_own_calls(rig, tmp_path, box):
    locked = Box("locked", permission="wifi")
    code = ("send(type='request', id=1, do='locked.echo')\nsend(type='request', id=2, do='box.own')\n"
            "send(type='request', id=3, do='locked.watch')\n" + SHOW)
    r = raw(rig, tmp_path, code, [box, locked])
    r.until(lambda: text(r).count('"ok": false') == 3)
    assert r.core.front is not None and "secret" not in text(r)


def test_our_own_app_may_do_more(rig, tmp_path, box):
    r = raw(rig, tmp_path, "send(type='request', id=2, do='box.own')\n" + SHOW, [box], own=lambda app: app.id == "test.demo")
    r.until(lambda: "secret" in text(r))


def test_too_many_requests_are_busy(rig, tmp_path, box):
    r = raw(rig, tmp_path, "for i in range(9): send(type='request', id=i, do='box.slow')\n" + SHOW, [box])
    r.until(lambda: '"ok": false' in text(r))
    assert '"id": 8' in text(r) and text(r).count("reply") == 1
    box.go.set()
    r.until(lambda: text(r).count("slow done") == 8)


@pytest.mark.parametrize("do", ["crash", "huge", "odd"])
def test_a_broken_service_hides_the_arguments(rig, tmp_path, box, caplog, do):
    r = raw(rig, tmp_path, f"send(type='request', id=1, do='box.{do}', args={{'password': 'hunter22'}})\n" + SHOW, [box])
    r.until(lambda: "Something went wrong" in text(r))
    assert "hunter22" not in text(r) + caplog.text and r.core.front is not None


# -- somebody has left -------------------------------------------------------------------

def test_late_reply_does_not_reach_the_next_app(rig, tmp_path, box):
    a = write_app(tmp_path / "a", HELLO + "send(type='request', id=1, do='box.slow')\nsend(type='request', id=2, do='box.watch')\n" + SHOW)
    b = write_app(tmp_path / "b", HELLO + "say('up')\n" + SHOW, name="Second", app_id="test.second")
    r = rig(a, b, services=[box])
    r.core.launch("test.demo")
    r.until(lambda: box.seen and '"id": 2' in text(r))
    r.core.launch("test.second")
    r.until(r.said("up"))
    box.go.set()
    box.changed()
    r.run_for(0.4)
    assert "slow" not in text(r) and "event" not in text(r)


def test_a_hanging_service_blocks_nothing(rig, tmp_path, box):
    other = Box("other")
    r = raw(rig, tmp_path, "send(type='request', id=1, do='box.slow')\n"
                           "send(type='request', id=2, do='other.echo')\n" + SHOW, [box, other])
    r.until(lambda: '"id": 2' in text(r))
    r.controls.push("home")
    r.until(lambda: r.core.front is None, 1)
    r.controls.push("power_off")
    r.until(lambda: r.offs == [True], 3.5)
    assert box.closed and other.closed


def test_a_service_that_does_not_close_cannot_stop_power_off(rig, tmp_path, box):
    box.close = lambda: time.sleep(6)
    r = raw(rig, tmp_path, "say('up')\n" + SHOW, [box])
    r.until(r.said("up"))
    began = time.monotonic()
    r.controls.push("power_off")
    r.until(lambda: r.offs == [True], 6)
    assert time.monotonic() - began < 5


# -- watching ----------------------------------------------------------------------------

def test_watch_sends_the_state_and_every_change(rig, tmp_path, box):
    r = raw(rig, tmp_path, "send(type='request', id=1, do='box.watch')\n" + SHOW, [box])
    r.until(r.said('{"id": 1, "ok": true, "result": {"value": 0}, "type": "reply"}'))
    box.value = 5
    box.changed()
    r.until(r.said('{"name": "box", "type": "event", "value": {"value": 5}}'))


def event(text):
    return f'{{"error": "{text}", "name": "box", "type": "event"}}'


def broken(box, text):
    def state():
        raise ServiceError(text)
    box.state = state
    box.changed()


def test_watching_app_hears_that_a_service_died_and_came_back(rig, tmp_path, box):
    r = raw(rig, tmp_path, "send(type='request', id=1, do='box.watch')\n" + SHOW, [box])
    r.until(r.said('{"id": 1, "ok": true, "result": {"value": 0}, "type": "reply"}'))
    broken(box, "Gone")
    r.until(r.said(event("Gone")))
    box.changed(), box.changed()
    r.run_for(0.2)
    assert r.runner.log().count(event("Gone")) == 1         # once, not at every try
    broken(box, "Really gone")
    r.until(r.said(event("Really gone")))
    del box.state
    box.changed()
    r.until(r.said('{"name": "box", "type": "event", "value": {"value": 0}}'))
    broken(box, "Really gone")
    r.until(lambda: r.runner.log().count(event("Really gone")) == 2)


def test_first_answer_was_an_error_already(rig, tmp_path, box):
    broken(box, "Starting")
    r = raw(rig, tmp_path, "send(type='request', id=1, do='box.watch')\n" + SHOW, [box])
    r.until(r.said('{"error": "Starting", "id": 1, "ok": false, "type": "reply"}'))
    box.changed()
    r.run_for(0.2)
    assert '"event"' not in text(r)             # the app knows that
    broken(box, "Not there")
    r.until(r.said(event("Not there")))


def test_a_call_that_fails_is_no_news_about_the_service(rig, tmp_path, box):
    r = raw(rig, tmp_path, "send(type='request', id=1, do='box.watch')\nsend(type='request', id=2, do='box.fail')\n" + SHOW, [box])
    r.until(r.said('{"error": "No answer", "id": 2, "ok": false, "type": "reply"}'))
    broken(box, "No answer")
    r.until(r.said(event("No answer")))


def test_a_state_that_crashes_hides_why(rig, tmp_path, box, caplog):
    r = raw(rig, tmp_path, "send(type='request', id=1, do='box.watch')\n" + SHOW, [box])
    r.until(r.said('{"id": 1, "ok": true, "result": {"value": 0}, "type": "reply"}'))

    def state():
        raise RuntimeError("secret")
    box.state = state
    box.changed()
    r.until(r.said(event("Something went wrong")))
    assert "secret" not in text(r) + caplog.text


def test_nobody_gets_events_unasked(rig, tmp_path, box):
    r = raw(rig, tmp_path, "say('up')\n" + SHOW, [box])
    r.until(r.said("up"))
    box.changed()
    broken(box, "Gone")
    r.run_for(0.3)
    assert "event" not in text(r)


# -- the library -------------------------------------------------------------------------

def test_library_gives_each_answer_to_the_right_function(rig, tmp_path, box):
    other = Box("other")
    r = lib(rig, tmp_path, "app.request('box.slow', done=lambda x: print('first', x))\n"
                           "app.request('other.echo', {'n': 7}, lambda x: print('second', x))", [box, other])
    r.until(r.said("second {'n': 7}"))
    box.go.set()
    r.until(r.said("first slow done"))


def test_library_error(rig, tmp_path, box):
    r = lib(rig, tmp_path, "app.request('box.fail', failed=lambda e: print('failed:', e, app.ui.open))\n"
                           "app.request('box.fail')\n"
                           "@app.on_tick(fps=20)\ndef tick(dt):\n    if app.ui.open: print('message')", [box])
    r.until(r.said("failed: No answer False"))
    r.until(r.said("message"))


def test_library_sends_many_requests_without_being_refused(rig, tmp_path, box):
    r = lib(rig, tmp_path, "for i in range(30): app.request('box.echo', {'n': i}, lambda x: print(x['n']))", [box])
    r.until(r.said("29"))
    assert r.runner.log() == [str(i) for i in range(30)]


def test_library_watch(rig, tmp_path, box):
    r = lib(rig, tmp_path, "app.watch('box', lambda s: print('one', s['value']))\n"
                           "app.watch('box', lambda s: print('two', s['value']))", [box])
    r.until(r.said("two 0"))
    box.value = 3
    box.changed()
    r.until(r.said("one 3"))
    r.until(r.said("two 3"))


def test_volume_adds_up_steps(rig, tmp_path):
    volume = Box("volume")
    r = lib(rig, tmp_path, "app.on_move(app.volume.change)\n@app.on_draw\ndef draw(s): print('up')", [volume])
    r.until(r.said("up"))
    for _ in range(40):
        r.controls.push("move")
        r.core.step(0)
    r.until(lambda: volume.value == 40)
    assert len(volume.seen) < 40


def test_music_and_wifi_calls(rig, tmp_path):
    music, wifi, seen = Service(), Service(), []
    music.name, wifi.name = "music", "wifi"
    keep = lambda name: Call(lambda a: seen.append((name, a)))
    music.calls = {n: keep(n) for n in ("toggle", "next", "previous", "list", "letters", "play")}
    wifi.calls = {n: keep(n) for n in ("scan", "join")}
    r = lib(rig, tmp_path, """
m, end = app.music, lambda *a: None
m.toggle(), m.next(), m.previous(), m.list("artist", "7", 50, end), m.letters("songs", end)
m.play("playlist", "p", at=3), m.play("songs", shuffle=True)
app.wifi.scan(end), app.wifi.join("h", "pass"), app.wifi.join("c")
""", [music, wifi])
    r.until(lambda: len(seen) == 10)
    assert [s for s in seen if s[0] not in ("scan", "join")] == [
        ("toggle", {}), ("next", {}), ("previous", {}), ("list", {"what": "artist", "id": "7", "first": 50}),
        ("letters", {"what": "songs"}), ("play", {"what": "playlist", "id": "p", "at": 3, "shuffle": False}),
        ("play", {"what": "songs", "id": None, "at": 0, "shuffle": True})]
    assert [s for s in seen if s[0] in ("scan", "join")] == [
        ("scan", {}), ("join", {"id": "h", "password": "pass"}), ("join", {"id": "c", "password": None})]


# -- found in the review -------------------------------------------------------------------

def test_an_app_can_connect_only_once(rig, tmp_path, box):
    r = raw(rig, tmp_path, """
for i in range(8): send(type='request', id=i, do='box.slow')
s.recv(1)
s.close()
s = socket.socket(socket.AF_UNIX)
s.connect(os.environ["SHUFFY_SOCKET"])
try: answer = s.recv(1)
except OSError: answer = b''
say('again' if answer else 'refused')
time.sleep(60)
""", [box])
    r.until(r.said("refused"))
    assert "again" not in text(r)
    r.until(lambda: r.core.front is None)       # it had its chance


def test_waiting_requests_are_dropped_with_the_app(rig, tmp_path, box):
    r = raw(rig, tmp_path, "for i in range(8): send(type='request', id=i, do='box.slow')\nsay('up')\n" + SHOW, [box])
    r.until(lambda: box.seen and r.said("up")())
    r.controls.push("home")
    r.until(lambda: not r.runner.running())
    box.go.set()
    r.run_for(0.3)
    assert box.seen == ["slow"]


def test_quick_calls_do_not_wait_for_slow_ones(rig, tmp_path, box):
    box.calls["known"] = Call(lambda a: "at once", quick=True)
    r = raw(rig, tmp_path, "send(type='request', id=1, do='box.slow')\nsend(type='request', id=2, do='box.known')\n" + SHOW, [box])
    r.until(lambda: "at once" in text(r))


def test_ordinary_apps_cannot_watch_what_is_our_own(rig, tmp_path, box):
    box.calls = {"own": Call(lambda a: 1, own=True)}
    r = raw(rig, tmp_path, "send(type='request', id=1, do='box.watch')\n" + SHOW, [box])
    r.until(lambda: '"ok": false' in text(r))
    box.changed()
    r.run_for(0.2)
    assert "value" not in text(r)


def test_library_hears_that_a_service_stopped_working(rig, tmp_path, box):
    r = lib(rig, tmp_path, "app.watch('box', lambda s: print('state', s['value']), lambda e: print('failed', e))\n"
                           "app.watch('box', lambda s: print('other', s['value']))", [box])
    r.until(lambda: "other" in text(r))
    broken(box, "gone")
    r.until(r.said("failed gone"))
    del box.state
    box.changed()
    r.until(lambda: text(r).count("other") == 2 and text(r).count("state") == 2)     # it lives on
