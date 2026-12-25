import re
import subprocess
import sys
from pathlib import Path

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
    assert r.core.home.notice == "Demo stopped"
    r.until(r.said("ValueError: no such place"))
    assert "in slow" in "\n".join(r.runner.log())


def test_quit_runs_on_close(rig, tmp_path):
    r = start(rig, tmp_path, COUNTER.replace("def select(): print(\"select\")", "def select(): app.quit()")
              .replace("app.run()", "@app.on_close\ndef bye(): print('bye')\napp.run()"))
    r.until(lambda: r.shown[-1] == text_frame(0))
    r.controls.push("select")
    r.until(r.said("ended"))
    r.until(lambda: r.core.front is None)
    assert r.runner.log().count("bye") == 1 and r.core.home.notice == ""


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
