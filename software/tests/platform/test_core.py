import socket
import threading
import time

from helpers import HELLO, RAW, alive, write_app

from shuffy.sdk.screen import Screen

IDLE = HELLO + "say('up')\nfor m in messages():\n    say(m)\n    if m.get('type') == 'close': sys.exit(0)\n"


def test_app_gets_welcome_and_its_frame_is_shown(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", HELLO + "frame(0xAA)\nfor m in messages(): say(m)\n"))
    r.core.launch("test.demo")
    r.until(r.said("{'type': 'frame_done'}"))
    assert r.shown[-1] == b"\xaa" * 1024
    assert "{'type': 'welcome', 'width': 128, 'height': 64, 'permissions': []}" in r.runner.log()


def test_inputs_reach_the_app_but_system_inputs_do_not(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", IDLE))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    for name, value in (("move", -3), ("select", 1), ("alt", 1), ("home", 1)):
        r.controls.push(name, value)
    r.until(lambda: not r.runner.running())
    r.until(r.said("{'type': 'close'}"))
    assert [l for l in r.runner.log() if "input" in l] == [
        "{'type': 'input', 'name': 'move', 'value': -3}",
        "{'type': 'input', 'name': 'select', 'value': 1}",
        "{'type': 'input', 'name': 'alt', 'value': 1}"]


def test_home_closes_a_polite_app(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", IDLE))
    home = r.shown[-1]
    r.core.launch("test.demo")
    r.until(r.said("up"))
    assert r.shown[-1] != home
    r.controls.push("home")
    r.until(lambda: r.core.front is None)
    assert r.shown[-1] == home              # at once, without waiting for the app
    r.until(lambda: not r.runner.running(), seconds=1.5)
    r.run_for(0.1)
    assert r.shown[-1] == home and r.core.home.notice == ""


def test_frames_of_a_closing_app_are_not_shown(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", HELLO + "say('up')\nfor m in messages():\n"
                      "    if m['type'] == 'close':\n        frame(0xAA)\n        time.sleep(0.2)\n        break\n"))
    home = r.shown[-1]
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.controls.push("home")
    r.until(lambda: r.core.front is None)
    r.until(lambda: not r.runner.running())
    r.run_for(0.1)
    assert r.shown[-1] == home


FROZEN = HELLO + ("signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                  "say('child', subprocess.Popen(['sleep', '60']).pid)\nsay('up')\nwhile True: pass\n")


def test_home_kills_a_frozen_app_and_its_children(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", FROZEN))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    child = int(next(l for l in r.runner.log() if l.startswith("child")).split()[1])
    r.controls.push("home")
    r.until(lambda: not r.runner.running() and not alive(child), seconds=3)


def test_another_app_can_start_while_the_last_one_is_still_closing(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", FROZEN), write_app(tmp_path / "b", IDLE, name="Second", app_id="test.second"))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.core.go_home()
    r.core.launch("test.second")
    r.until(lambda: "{'type': 'welcome', 'width': 128, 'height': 64, 'permissions': []}" in r.runner.log(), seconds=3)
    assert r.core.front.id == "test.second"
    r.run_for(2.3)                          # the first app's deadline must not hit the second one
    assert r.core.front.id == "test.second" and r.runner.running()


def test_power_off_with_a_frozen_app(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", FROZEN))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.controls.push("power_off", times=3)
    r.until(lambda: r.core.off, seconds=3)
    r.run_for(0.1)
    assert r.offs == [True] and not r.runner.running()


def test_power_off_from_home(rig):
    r = rig()
    r.controls.push("power_off")
    r.until(lambda: r.core.off, seconds=0.5)
    assert r.offs == [True]


def test_nothing_starts_after_power_off(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", IDLE))
    r.controls.push("power_off")
    r.controls.push("select")
    r.until(lambda: r.core.off)
    assert r.core.front is None and not r.runner.running()


def test_crash_goes_home_with_a_notice(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", HELLO + "raise RuntimeError('broken app')\n"))
    r.core.launch("test.demo")
    r.until(lambda: r.core.front is None)
    assert r.core.home.notice == "Demo stopped"
    r.until(r.said("RuntimeError: broken app"))


def test_normal_end_has_no_notice(rig, tmp_path):
    for i, end in enumerate(("send(type='quit')\ntime.sleep(0.1)\n", "sys.exit(0)\n")):
        r = rig(write_app(tmp_path / str(i), HELLO + "next(messages())\n" + end))
        r.core.launch("test.demo")
        r.until(lambda: r.core.front is None)
        r.until(lambda: not r.runner.running())
        assert r.core.home.notice == ""


def test_exit_before_connecting_goes_home(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", "raise SystemExit(1)"))
    r.core.launch("test.demo")
    r.until(lambda: r.core.front is None)
    assert r.core.home.notice == "Demo stopped"


def test_app_that_never_says_hello(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", RAW + "say('up')\ntime.sleep(60)\n"))
    r.core.hello_s = 0.5
    r.core.launch("test.demo")
    r.until(lambda: r.core.front is None, seconds=3)
    assert r.core.home.notice == "Demo did not start" and not r.runner.running()


def test_app_for_a_newer_shuffy(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", RAW + "send(type='hello', api=2)\ntime.sleep(60)\n"))
    r.core.launch("test.demo")
    r.until(lambda: r.core.front is None)
    assert "stopped" in r.core.home.notice and not r.runner.running()


def test_program_that_cannot_be_started(rig, tmp_path):
    m = write_app(tmp_path / "a", "")
    (tmp_path / "a" / "main.py").unlink()
    r = rig(m)
    r.core.launch("test.demo")
    r.until(lambda: r.core.front is None)
    assert r.core.home.notice == "Demo stopped"


def test_rubbish_stops_the_app_not_the_core(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", HELLO + "s.sendall(b'\\xff' * 5000)\ntime.sleep(60)\n"),
            write_app(tmp_path / "b", IDLE, app_id="test.second"))
    r.core.launch("test.demo")
    r.until(lambda: r.core.front is None)
    assert r.core.home.notice == "Demo stopped"
    r.core.launch("test.second")
    r.until(r.said("up"))


def test_app_that_never_reads_is_stopped(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", HELLO + "say('up')\ntime.sleep(60)\n"))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.controls.push("select", times=100_000)
    started = time.monotonic()
    r.until(lambda: r.core.front is None)
    assert time.monotonic() - started < 3 and r.core.home.notice == "Demo stopped"


def test_moves_are_added_up_for_an_app_that_reads_late(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", HELLO + "say('up')\ntime.sleep(1)\ntotal = 0\n"
                      "for m in messages():\n    if m['type'] == 'input': total += m['value']\n"
                      "    if total == 50000: say('all there')\n"))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.controls.push("move", times=50_000)
    r.until(r.said("all there"))


def test_app_that_floods_the_screen_cannot_block_home(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", HELLO + "say('up')\nwhile True: frame(0x55)\n"))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.run_for(0.3)
    r.controls.push("home")
    r.until(lambda: r.core.front is None, seconds=0.5)


def test_stranger_cannot_connect(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", "import time; print('up', flush=True); time.sleep(60)"))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(2)
    s.connect(str(r.short / "app.sock"))
    r.run_for(0.1)
    assert s.recv(100) == b"" and r.core.front.id == "test.demo"


def test_screen_failure_does_not_stop_the_core(rig, tmp_path):
    def broken(frame):
        raise OSError("no display")
    r = rig(write_app(tmp_path / "a", IDLE), show=broken)
    r.controls.push("select")
    r.until(r.said("up"))
    r.controls.push("power_off")
    r.until(lambda: r.core.off)


def test_home_list_scrolls_and_selects(rig, tmp_path):
    apps = [write_app(tmp_path / str(i), IDLE, name=f"App {i}", app_id=f"test.app{i}") for i in range(8)]
    r = rig(*apps)
    r.controls.push("move", 5)
    r.controls.push("select")
    r.until(lambda: r.core.front is not None)
    assert r.core.front.name == "App 5"


def test_home_list_stops_at_both_ends(rig, tmp_path):
    apps = [write_app(tmp_path / str(i), IDLE, name=f"App {i}", app_id=f"test.app{i}") for i in range(3)]
    r = rig(*apps)
    r.controls.push("move", 99)
    r.controls.push("move", -1)
    r.controls.push("select")
    r.until(lambda: r.core.front is not None)
    assert r.core.front.name == "App 1"


def test_no_apps_installed(rig):
    r = rig()
    expected = Screen()
    expected.text(0, 0, "No apps yet")
    assert r.shown[-1] == expected.frame()
    r.controls.push("move")
    r.controls.push("select")
    r.run_for(0.1)
    assert r.core.front is None


def test_notice_goes_away_with_the_next_input(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", "raise SystemExit(1)"))
    clean = r.shown[-1]
    r.core.launch("test.demo")
    r.until(lambda: r.core.front is None)
    assert r.shown[-1] != clean
    r.controls.push("move")
    r.run_for(0.1)
    assert r.shown[-1] == clean


def test_idle_core_does_not_spin(rig):
    r = rig()
    threading.Timer(0.4, r.core.wake).start()
    started, cpu = time.monotonic(), time.process_time()
    r.core.step()
    assert time.monotonic() - started >= 0.35 and time.process_time() - cpu < 0.1


def test_app_output_that_is_not_text(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", "import os, time\nos.write(1, b'\\xff\\xfe ok\\n' + b'x' * 100000 + b'\\n')\ntime.sleep(60)"))
    r.core.launch("test.demo")
    r.until(lambda: any("ok" in l for l in r.runner.log()))
    r.until(lambda: sum(map(len, r.runner.log())) >= 100000)


SAVES = HELLO + ("say('up')\nfor m in messages():\n    if m['type'] == 'close':\n        time.sleep(0.4)\n"
                 "        with open(os.environ['SHUFFY_DATA'] + '/saved', 'a') as f: f.write('x')\n        break\n")


def saved(tmp_path):
    file = tmp_path / "data" / "test.demo" / "saved"
    return len(file.read_text()) if file.exists() else 0


def test_going_home_and_straight_back_lets_the_app_save(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", SAVES))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.controls.push("home")
    r.core.step(0)
    r.controls.push("select")
    r.until(lambda: saved(tmp_path) == 1)
    r.until(lambda: r.core.front is not None and r.core._greeted)


def test_starting_the_running_app_again_lets_it_save(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", SAVES))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    first = r.runner.pid
    r.core.launch("test.demo")
    r.until(lambda: r.runner.pid != first and r.core.front is not None and r.core._greeted)
    assert saved(tmp_path) == 1


def test_closing_the_core_lets_the_app_save(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", SAVES))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.close()
    assert saved(tmp_path) == 1 and not r.runner.running()


def test_closing_the_core_does_not_wait_for_a_frozen_app(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", FROZEN))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    started = time.monotonic()
    r.close()
    assert time.monotonic() - started < 3 and not r.runner.running()


def test_home_while_the_app_is_still_starting(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", RAW + "say('up')\ntime.sleep(0.5)\nsend(type='hello', api=1)\n"
                      "for m in messages(): say(m['type'])\n"))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.controls.push("home")
    r.until(r.said("close"), seconds=1.5)


def test_waiting_start_can_be_called_off(rig, tmp_path):
    for name in ("home", "power_off"):
        r = rig(write_app(tmp_path / name, SAVES), write_app(tmp_path / (name + "2"), IDLE, app_id="test.second"))
        r.core.launch("test.demo")
        r.until(r.said("up"))
        r.core.go_home()
        home = r.shown[-1]
        r.core.launch("test.second")
        assert r.shown[-1] != home              # "Demo..." at once
        r.controls.push(name)
        r.run_for(0.8)
        assert r.core.front is None and not r.runner.running()
        assert r.shown[-1] == home if name == "home" else r.offs == [True]


def test_presses_while_waiting_do_nothing(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", SAVES), write_app(tmp_path / "b", IDLE, app_id="test.second"))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.core.go_home()
    r.core.launch("test.second")
    r.controls.push("select")                   # the first app is chosen in the home list
    r.until(lambda: r.core.front is not None)
    assert r.core.front.id == "test.second"
