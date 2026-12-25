import re
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import write_app

from shuffy.sdk.screen import Screen

SOFTWARE = Path(__file__).resolve().parents[2]

COUNTER = """
from shuffy import App
app = App()
total = 0
@app.on_move
def move(steps):
    global total
    total += steps
    print("total", total)
@app.on_select
def select(): print("select")
@app.on("alt")
def alt(value): print("alt", value)
@app.on_draw
def draw(screen): screen.text(0, 0, total)
app.run()
print("ended")
"""


def start(rig, tmp_path, code):
    r = rig(write_app(tmp_path / "app", code))
    r.core.launch("test.demo")
    return r


def text_frame(text):
    s = Screen()
    s.text(0, 0, text)
    return s.frame()


def test_counter_app(rig, tmp_path):
    r = start(rig, tmp_path, COUNTER)
    r.until(lambda: r.shown[-1] == text_frame(0))
    r.controls.push("move", 3)
    r.controls.push("move", -1)
    r.controls.push("select")
    r.controls.push("alt")
    r.until(lambda: r.shown[-1] == text_frame(2))
    r.until(r.said("alt 1"))
    assert "select" in r.runner.log()


def test_input_without_a_handler_is_ignored(rig, tmp_path):
    r = start(rig, tmp_path, COUNTER)
    r.controls.push("something_new", 4)
    r.until(lambda: r.shown[-1] == text_frame(0))
    r.controls.push("something_new", 4)
    r.controls.push("move")
    r.until(lambda: r.shown[-1] == text_frame(1))


def test_fast_moves_are_added_up(rig, tmp_path):
    r = start(rig, tmp_path, COUNTER.replace("def draw(screen):", "def draw(screen):\n    import time; time.sleep(0.1)\n   "))
    r.until(lambda: r.shown[-1] == text_frame(0))
    for _ in range(200):
        r.controls.push("move")
        r.core.step(0.001)
    r.until(lambda: r.shown[-1] == text_frame(200), seconds=2)


def test_moves_and_presses_keep_their_order(rig, tmp_path):
    r = start(rig, tmp_path, """
import time
from shuffy import App
app = App()
got = []
@app.on_move
def move(steps): got.append(steps)
@app.on_select
def select():
    got.append("s")
    if got.count("s") == 2: print(got)
@app.on_draw
def draw(screen): print("up"); time.sleep(0.3)
app.run()
""")
    r.until(r.said("up"))
    for name in ("move", "move", "select", "move", "select"):
        r.controls.push(name)
    r.until(r.said("[2, 's', 1, 's']"))


def test_tick_rate(rig, tmp_path):
    r = start(rig, tmp_path, """
import time
from shuffy import App
app = App()
n, passed, first = 0, 0, None
@app.on_tick(fps=30)
def tick(dt):
    global n, passed, first
    first = first or time.monotonic()
    n += 1; passed += dt
    if time.monotonic() - first >= 1.0:
        print("ticks", n, "passed", round(passed, 1)); app.quit()
@app.on_draw
def draw(screen): screen.pixel(n, 0)
app.run()
""")
    r.until(lambda: any(l.startswith("ticks") for l in r.runner.log()))
    n, passed = re.search(r"ticks (\d+) passed ([\d.]+)", "\n".join(r.runner.log())).groups()
    assert 20 <= int(n) <= 35 and 0.8 <= float(passed) <= 1.2


def test_a_pause_does_not_make_a_huge_step(rig, tmp_path):
    r = start(rig, tmp_path, """
import time
from shuffy import App
app = App()
steps = []
@app.on_tick(fps=20)
def tick(dt):
    steps.append(dt)
    if len(steps) == 1: time.sleep(1)
    if len(steps) == 3: print("biggest", max(steps)); app.quit()
app.run()
""")
    r.until(r.said("biggest 0.25"))


def test_app_without_ticks_sleeps(rig, tmp_path):
    r = start(rig, tmp_path, COUNTER.replace("app.run()", "import time\n@app.on_close\ndef bye(): print('cpu', time.process_time() - began < 0.1)\nbegan = time.process_time()\napp.run()"))
    r.until(lambda: r.shown[-1] == text_frame(0))
    r.run_for(0.7)
    r.controls.push("home")
    r.until(r.said("cpu True"))


def test_background_result_arrives_on_the_main_thread(rig, tmp_path):
    r = start(rig, tmp_path, """
import threading
from shuffy import App
app = App()
answer = "waiting"
def slow(): return "worker" if threading.current_thread() is not threading.main_thread() else "wrong"
def done(result):
    global answer
    answer = result if threading.current_thread() is threading.main_thread() else "wrong"
app.background(slow, done)
app.background(lambda: print("no answer needed"))
@app.on_draw
def draw(screen): screen.text(0, 0, answer)
app.run()
""")
    r.until(lambda: r.shown[-1] == text_frame("worker"))
    r.until(r.said("no answer needed"))


def test_background_error_ends_the_app(rig, tmp_path):
    r = start(rig, tmp_path, """
from shuffy import App
app = App()
def slow(): raise ValueError("no such place")
app.background(slow)
app.run()
""")
    r.until(lambda: r.core.front is None)
    assert r.core.menu.notice == "Demo stopped"
    r.until(r.said("ValueError: no such place"))
    assert "in slow" in "\n".join(r.runner.log())


def test_quit_runs_on_close(rig, tmp_path):
    r = start(rig, tmp_path, COUNTER.replace("def select(): print(\"select\")", "def select(): app.quit()")
              .replace("app.run()", "@app.on_close\ndef bye(): print('bye')\napp.run()"))
    r.until(lambda: r.shown[-1] == text_frame(0))
    r.controls.push("select")
    r.until(r.said("ended"))
    r.until(lambda: r.core.front is None)
    assert r.runner.log().count("bye") == 1 and r.core.menu.notice == ""


def test_home_runs_on_close(rig, tmp_path):
    r = start(rig, tmp_path, COUNTER.replace("app.run()", "@app.on_close\ndef bye(): print('bye')\napp.run()"))
    r.until(lambda: r.shown[-1] == text_frame(0))
    r.controls.push("home")
    r.until(r.said("ended"))
    assert r.runner.log().count("bye") == 1


def test_permissions_are_known(rig, tmp_path):
    m = write_app(tmp_path / "app", "from shuffy import App\napp = App()\n@app.on_draw\ndef d(s): print(app.permissions)\napp.run()\n")
    with open(tmp_path / "app" / "shuffy.toml", "a") as f:
        f.write('permissions = ["wifi"]\n')
    from shuffy.manifest import load_manifest
    r = rig(load_manifest(m.folder))
    r.core.launch("test.demo")
    r.until(r.said("('wifi',)"))


def test_started_without_shuffy_says_what_to_do(tmp_path):
    m = write_app(tmp_path / "app", COUNTER)
    p = subprocess.run([sys.executable, m.folder / "main.py"], capture_output=True, text=True,
                       env={"PATH": "/usr/bin", "PYTHONPATH": str(SOFTWARE)})
    assert p.returncode == 1 and p.stderr.strip() == "Start this app with: shuffy sim <folder>"


def test_import_shuffy_does_not_load_pillow():
    code = "import shuffy, sys; assert 'PIL' not in sys.modules; from shuffy import App; assert 'PIL' in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True)


def test_on_close_runs_when_shuffy_is_gone(rig, tmp_path):
    r = start(rig, tmp_path, COUNTER.replace("app.run()", "@app.on_close\ndef bye(): print('bye')\napp.run()"))
    r.until(lambda: r.shown[-1] == text_frame(0))
    r.core._disconnect()
    r.until(r.said("shuffy is gone"))
    assert r.runner.log().count("bye") == 1 and "Traceback" not in "\n".join(r.runner.log())


def test_on_close_runs_when_shuffy_goes_while_drawing(rig, tmp_path):
    r = start(rig, tmp_path, """
import time
from shuffy import App
app = App()
@app.on_tick(fps=1000)
def tick(dt): pass
@app.on_draw
def draw(screen): print("draw"); time.sleep(0.2)
@app.on_close
def bye(): print("bye")
app.run()
""")
    r.until(lambda: r.runner.log().count("draw") >= 2)
    r.core._disconnect()
    r.until(r.said("shuffy is gone"))
    assert r.runner.log().count("bye") == 1 and "Traceback" not in "\n".join(r.runner.log())


# -- back, double and triple clicks ----------------------------------------------------------

def test_back_ends_a_simple_app(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", """
from shuffy import App
app = App()
@app.on_draw
def draw(screen): print("up")
@app.on_close
def close(): print("bye")
app.run()
"""))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.controls.push("back")
    r.until(lambda: r.core.front is None)
    r.until(r.said("bye"))
    assert r.core.menu.notice == ""


@pytest.mark.parametrize("register", ["app.on_back", "app.on('back')"])
def test_on_back_can_stay(rig, tmp_path, register):
    r = rig(write_app(tmp_path / "a", f"""
from shuffy import App
app = App()
page = 2
@{register}
def back(*value):
    global page
    page -= 1
    print("page", page)
    return page > 0
@app.on_draw
def draw(screen): print("up")
app.run()
"""))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.controls.push("back")
    r.until(r.said("page 1"))
    r.run_for(0.2)
    assert r.core.front is not None
    r.controls.push("back")
    r.until(lambda: r.core.front is None)


def test_double_and_triple_handlers_ask_for_multi(rig, tmp_path):
    code = """
from shuffy import App
app = App()
%s
@app.on_draw
def draw(screen): print("up")
app.run()
"""
    double = "@app.on_double\ndef two(): print('two')\n@app.on_triple\ndef three(): print('three')"
    r = rig(write_app(tmp_path / "a", code % double), write_app(tmp_path / "b", code % "", app_id="test.second"))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    assert r.controls.multi
    r.controls.push("double"), r.controls.push("triple")
    r.until(r.said("three"))
    assert "two" in r.runner.log()
    r.core.launch("test.second")
    r.until(r.said("up"))
    assert not r.controls.multi


UI_APP = """
from shuffy import App
app = App()
@app.on_double
def two(): print("two")
@app.on_select
def select(): print("select")
@app.on_draw
def draw(screen): print("up")
%s
app.run()
"""


def test_back_closes_a_menu_not_the_app(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", UI_APP % "app.ui.menu('Pick', ['One'], print)"))
    r.core.launch("test.demo")
    r.until(lambda: r.core._greeted)
    r.controls.push("back")
    r.until(r.said("up"))
    r.run_for(0.2)
    assert r.core.front is not None


def test_ask_text_types_through_the_core(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", UI_APP % "app.ui.ask_text('Name', lambda t: print('got', t))"))
    r.core.launch("test.demo")
    r.until(lambda: r.core._greeted)
    for name, value in (("move", 2), ("select", 1), ("move", 1), ("double", 1), ("move", 2), ("select", 1),
                        ("move", -3), ("select", 1)):
        r.controls.push(name, value)        # the double click is the "h" and opening "ghi" again
    r.until(r.said("got hi"))
    assert "two" not in r.runner.log() and "select" not in r.runner.log()


@pytest.mark.parametrize("has, sent, printed", [("double", "triple", 3), ("triple", "double", 2)])
def test_quick_clicks_nobody_handles_are_clicks(rig, tmp_path, has, sent, printed):
    r = rig(write_app(tmp_path / "a", f"""
from shuffy import App
app = App()
@app.on_{has}
def quick(): print("quick")
@app.on_select
def select(): print("select")
@app.on_move
def move(n): print("moved")
@app.on_draw
def draw(screen): print("up")
app.run()
"""))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.controls.push(sent), r.controls.push("move")
    r.until(r.said("moved"))
    assert r.runner.log().count("select") == printed and "quick" not in r.runner.log()


def test_first_of_two_clicks_may_open_a_screen(rig, tmp_path):
    r = rig(write_app(tmp_path / "a", """
from shuffy import App
app = App()
@app.on_triple
def three(): print("three")
@app.on_select
def select(): app.ui.menu("Pick", ["One"], lambda n: print("picked", n))
@app.on_draw
def draw(screen): print("up")
app.run()
"""))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.controls.push("double")
    r.until(r.said("picked 0"))


def test_clicks_are_instant_in_a_list_and_wait_on_the_app(rig, tmp_path):
    from shuffy.core.controls import KnobControls
    import time
    r = rig(write_app(tmp_path / "a", """
from shuffy import App
app = App()
@app.on_double
def two(): print("two")
@app.on_select
def one(): print("one")
@app.on_draw
def draw(screen): print("up")
app.ui.menu("Pick", ["One"], print)
app.run()
"""), controls=KnobControls(False, time.monotonic()))
    def click():
        r.controls.button(True), r.run_for(0.03), r.controls.button(False), r.run_for(0.05)
    r.core.launch("test.demo")
    r.until(lambda: r.core._greeted)
    r.run_for(0.1)
    assert not r.controls.multi
    click()
    r.until(r.said("up"), 0.25)
    r.until(lambda: r.controls.multi)
    click(), click()
    r.until(r.said("two"))
    assert "one" not in r.runner.log()


def test_clicks_message_must_be_right(rig, tmp_path):
    from helpers import HELLO
    r = rig(write_app(tmp_path / "a", HELLO + "send(type='clicks', multi=1)\ntime.sleep(9)\n"))
    r.core.launch("test.demo")
    r.until(lambda: r.core.front is None)
    assert r.core.menu.notice == "Demo stopped" and not r.controls.multi


def test_multi_stays_off_for_an_app_that_is_ending(rig, tmp_path):
    from helpers import HELLO
    r = rig(write_app(tmp_path / "a", HELLO + "say('up')\nfor m in messages():\n    if m['type'] == 'close':\n"
                                              "        send(type='clicks', multi=True); time.sleep(0.5); break\n"))
    r.core.launch("test.demo")
    r.until(r.said("up"))
    r.controls.push("home")
    r.run_for(0.4)
    assert r.core.front is None and not r.controls.multi
