# shuffy core, app library and simulator: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `shuffy sim software/apps/breakout` opens a page on your computer where you play Breakout, written with the shuffy app library and run by the real shuffy core.

**Architecture:** The core is one thread waiting on sockets, controls and timers. Each app is its own process and talks to the core over a Unix socket. The simulator is the same core with a pretend screen and controls, shown on a local web page.

**Tech stack:** Python 3.11+, Pillow, pytest. Everything else is the standard library.

**Spec:** `docs/superpowers/specs/2026-12-25-shuffy-app-platform-design.md` (this plan is step 1 of its "Order of work").

**Later plans:** 2 packages, command, catalog. 3 sound, music, files, radios, settings. 4 one-line installer, trimmed Linux, SD image. 5 guides and website.

## Global constraints
- Python 3.11 is the oldest version supported (Bookworm); Trixie has 3.13.
- Screen: 128x64, one bit per pixel. A frame is exactly 1024 bytes, row by row, leftmost pixel in the highest bit.
- No code may open GPIO24.
- Physical controls are decided elsewhere. Only `core/controls.py` may know what a knob or a button is. All other code uses the input names `move`, `select`, `home`, `power_off`, or an extra name.
- `home` and `power_off` are never sent to an app.
- One app in front. Going home sends `close`; an app still running 2 s later is killed.
- The core opens no network port. The simulator's page listens on 127.0.0.1 only.
- The core sleeps when nothing happens: no fixed-rate loop.
- Today's player (`shuffy/app.py`, `shuffy.service`, `install.sh`) stays unchanged and its tests keep passing. It is replaced in plans 3 and 4.
- Simulator: Mac and Linux.
- Work on branch `app-platform`, one commit per task. Nothing is pushed.

## Review focus
1. The controls move faster than an app draws: steps are added together, none are lost and no backlog builds up. (Task 5)
2. An app exits or crashes before it ever connects: back to the home list with "stopped", not a blank screen. (Task 4)
3. Text the font cannot draw (emoji, Chinese): a placeholder is drawn, the app does not crash. (Task 5)
4. Power goes, or the disk is full, while settings are saved: the old settings are still there. (Task 6)
5. The simulator's port is taken, or the page is closed and opened again: it takes another port; a reopened page shows the current screen at once. (Task 7)

## Files

```
software/pyproject.toml              package, `shuffy` command, pytest settings
software/shuffy/__init__.py          exports App (loaded only when asked for)
software/shuffy/manifest.py          reads and checks shuffy.toml
software/shuffy/core/protocol.py     messages to bytes and back
software/shuffy/core/controls.py     physical controls to named inputs (stand-in)
software/shuffy/core/runner.py       starts and stops an app process
software/shuffy/core/home.py         the home list
software/shuffy/core/core.py         the core: sockets, front app, routing
software/shuffy/sdk/app.py           App
software/shuffy/sdk/screen.py        Screen
software/shuffy/sdk/ui.py            menu, confirm, message, ask_text
software/shuffy/sdk/data.py          saved settings
software/shuffy/sim/server.py        local web page server
software/shuffy/sim/page.html        the page
software/shuffy/cli.py               shuffy new, shuffy sim
software/shuffy/template/            what `shuffy new` copies
software/apps/breakout/              the game
docs/apps/README.md                  write your first app
docs/apps/protocol.md                the protocol, for other languages
software/tests/platform/             tests for all of the above
```

---

### Task 1: Package and protocol

**Files:** Create `software/pyproject.toml`, `software/shuffy/core/__init__.py`, `software/shuffy/core/protocol.py`. Test `software/tests/platform/test_protocol.py`.

**Interfaces — produces:**
- `VERSION = 1`, `FRAME_BYTES = 1024`, `MAX_MESSAGE = 65536`
- `encode_json(message: dict) -> bytes`, `encode_frame(frame: bytes) -> bytes`
- `class ProtocolError(ValueError)`
- `class Decoder: feed(self, data: bytes) -> list[dict | bytes]` (dict for JSON, bytes for a frame)

A message is: length of the content (4 bytes, big-endian), type (`J` or `F`), content. JSON is UTF-8 and must be an object with a string `"type"`.

- [ ] **Step 1:** Branch and package. `git switch -c app-platform`. `pyproject.toml`: name `shuffy`, version `0.1.0`, `requires-python = ">=3.11"`, dependency `pillow>=9.4`, extra `dev = ["pytest"]`, script `shuffy = "shuffy.cli:main"`, package data `sim/page.html` and `template/*`. Then `uv venv software/.venv --python 3.11 && uv pip install --python software/.venv -e 'software[dev]'`; add `software/.venv/` and `*.egg-info/` to `.gitignore`.
- [ ] **Step 2:** Run today's tests as a baseline: `cd software && .venv/bin/python -m pytest -q`. Note any failure before changing code.
- [ ] **Step 3:** Write the failing tests.

```python
def test_round_trip_in_single_bytes():
    data = encode_json({"type": "hello", "name": "é"}) + encode_frame(b"\x80" * 1024)
    d, out = Decoder(), []
    for i in range(len(data)):
        out += d.feed(data[i:i + 1])
    assert out == [{"type": "hello", "name": "é"}, b"\x80" * 1024]

def test_two_messages_in_one_read():
    assert Decoder().feed(encode_json({"type": "a"}) + encode_json({"type": "b"})) == [{"type": "a"}, {"type": "b"}]

def test_wrong_frame_size_is_refused_when_sending():
    with pytest.raises(ValueError): encode_frame(b"\x00" * 1023)

@pytest.mark.parametrize("bad", [
    b"\x00\x00\x00\x02J[]",                     # not an object
    b"\x00\x00\x00\x02J{}",                     # no type
    b"\x00\x00\x00\x02J\xff\xff",               # not UTF-8
    b"\x00\x00\x00\x01X0",                      # unknown kind
    b"\x00\x00\x00\x01F0",                      # short frame
    (65537).to_bytes(4, "big") + b"J",          # too long: refused before the content arrives
])
def test_rubbish_raises(bad):
    with pytest.raises(ProtocolError): Decoder().feed(bad)
```

- [ ] **Step 4:** Run `.venv/bin/python -m pytest tests/platform/test_protocol.py -q`. Expected: import error.
- [ ] **Step 5:** Implement `protocol.py`. Deeply nested JSON (`RecursionError`) also becomes `ProtocolError`.
- [ ] **Step 6:** Run the whole suite. Expected: all pass, baseline unchanged.
- [ ] **Step 7:** Commit `feat: add app protocol and package setup`.

### Task 2: Manifest

**Files:** Create `software/shuffy/manifest.py`. Test `software/tests/platform/test_manifest.py`.

**Interfaces — produces:**
- `PERMISSIONS = ("sound", "music", "network", "wifi", "bluetooth", "files", "files-write")`, `API = 1`
- `@dataclass(frozen=True) class Manifest`: `id: str, name: str, version: str, api: int, run: str, permissions: tuple[str, ...], requires: tuple[str, ...], folder: Path`
- `load_manifest(folder: Path) -> Manifest`, `class ManifestError(ValueError)` (message names the field and says what is wrong)

Rules: `id` matches `[a-z0-9-]+(\.[a-z0-9-]+)+`, at most 100 characters; `name` 1 to 20 characters, printable, no line breaks; `version` is three numbers with dots; `api` is 1; `run` is a relative path that exists and, with links followed, is inside the folder; `permissions` and `requires` may be left out; unknown permissions are an error, unknown extra fields are ignored.

- [ ] **Step 1:** Write the failing tests, with a helper `make(tmp_path, **changes)` that writes a valid `shuffy.toml` and `main.py`.

```python
def test_valid(tmp_path):
    m = load_manifest(make(tmp_path))
    assert (m.id, m.name, m.permissions) == ("io.github.someone.demo", "Demo", ())

@pytest.mark.parametrize("change, word", [
    ({"id": "../evil"}, "id"), ({"id": "single"}, "id"), ({"name": ""}, "name"),
    ({"name": "a\nb"}, "name"), ({"name": "x" * 21}, "name"), ({"version": "1.0"}, "version"),
    ({"api": 2}, "api"), ({"run": "../main.py"}, "run"), ({"run": "/bin/sh"}, "run"),
    ({"run": "missing.py"}, "run"), ({"permissions": ["root"]}, "permissions"),
    ({"permissions": "sound"}, "permissions"),
])
def test_refused(tmp_path, change, word):
    with pytest.raises(ManifestError, match=word): load_manifest(make(tmp_path, **change))

def test_run_may_not_be_a_link_out_of_the_folder(tmp_path): ...   # main.py -> a file outside: ManifestError "run"
def test_missing_file_and_broken_toml(tmp_path): ...              # both ManifestError, naming shuffy.toml
```

- [ ] **Step 2:** Run them. Expected: import error.
- [ ] **Step 3:** Implement `manifest.py` with `tomllib`.
- [ ] **Step 4:** Run them. Expected: pass.
- [ ] **Step 5:** Commit `feat: add app manifest`.

### Task 3: Controls as a separate piece

**Files:** Create `software/shuffy/core/controls.py`. Test `software/tests/platform/test_controls.py`.

**Interfaces:**
- Consumes: `shuffy.buttons.GestureDecoder` (`update(pressed, now) -> "click" | "double" | "long" | None`, `swallow(now)`).
- Produces:
  - `@dataclass(frozen=True) class Input: name: str; value: int = 1`
  - `SYSTEM = frozenset({"home", "power_off"})`
  - `class Controls(Protocol)`: `filenos(self) -> list[int]`; `poll(self, now: float) -> list[Input]`; `next_wakeup(self, now: float) -> float | None` (`None` = sleep until a file is ready)
  - `class KnobControls`: the stand-in. `__init__(self, start_pressed: bool, now: float)`, plus `turned(self, steps: int)` and `button(self, pressed: bool)`, which the hardware reader of plan 4 will call. `filenos()` returns `[]`.

The file's first lines say it is a stand-in until the controls are decided, and that a replacement must provide `move`, `select`, `home` and `power_off`.

- [ ] **Step 1:** Write the failing tests.

```python
def test_turns_add_up():            # turned(2), turned(1), turned(-1) -> [Input("move", 2)]; again -> []
def test_turns_that_cancel_out():   # turned(1), turned(-1) -> []
def test_click_is_select():         # down 0.1 s, up, polled 0.4 s later -> [Input("select")]
def test_double_click_is_alt():     # -> [Input("alt")] and no select
def test_hold_two_seconds_is_power_off():   # still held at 2.0 s -> [Input("power_off")], once
def test_the_press_that_started_shuffy_is_nothing():  # start_pressed=True, held 5 s, released -> []
def test_sleeps_when_idle():        # next_wakeup(now) is None
def test_wakes_while_a_press_is_open():     # pressed, or a click waiting for a second one -> now + 0.05
```

- [ ] **Step 2:** Run them. Expected: import error.
- [ ] **Step 3:** Implement. A click counts as waiting from release until `config.DOUBLE_CLICK_GAP_S` has passed.
- [ ] **Step 4:** Run them, then check the rule: `grep -rniE "knob|encoder|gesture" shuffy/core shuffy/sdk --include=*.py -l`. Expected: only `controls.py`.
- [ ] **Step 5:** Commit `feat: add replaceable controls layer`.

### Task 4: The core

**Files:** Create `software/shuffy/core/runner.py`, `core/home.py`, `core/core.py`. Test `software/tests/platform/test_core.py`, `tests/platform/helpers.py`.

**Interfaces:**
- Consumes: Tasks 1 to 3.
- Produces:
  - `class ProcessRunner`: `start(self, manifest: Manifest, socket_path: Path) -> None`; `running(self) -> bool`; `kill(self) -> None` (whole process group, returns when it is gone); `owns(self, pid: int) -> bool`; `log(self) -> list[str]` (last 200 lines). A `.py` file runs with the current Python, anything else is executed. Working folder = app folder; environment gets `SHUFFY_SOCKET`, `SHUFFY_DATA`, `PYTHONUNBUFFERED=1`. Output is read as UTF-8 with bad bytes replaced. `__init__(self, data_root: Path)`; each app's data is `data_root/<id>`.
  - `class Home`: `__init__(self, names: list[str])`, `input(self, event: Input) -> int | None` (chosen index), `notice: str`, `draw(self) -> bytes` (a frame)
  - `class Core`: `__init__(self, *, show: Callable[[bytes], None], controls: Controls, runner, apps: list[Manifest], socket_path: Path, poweroff: Callable[[], None], clock=time.monotonic)`; `launch(self, app_id: str)`, `go_home(self, notice: str = "")`, `step(self, timeout: float | None = None)`, `run(self)`, `wake(self)` (safe from another thread), `close(self)`; attributes `front: Manifest | None`, `off: bool`

Behaviour:
- One connection at a time, and only from a process the runner owns; others are closed at once. Peer process: `SO_PEERCRED` on Linux, `LOCAL_PEERPID` on Mac.
- First message must be `{"type": "hello", "api": 1}` within 10 s, otherwise "did not start". The answer is `{"type": "welcome", "width": 128, "height": 64, "permissions": [...]}`.
- Each frame is shown, then `{"type": "frame_done"}` is sent. Inputs are sent as `{"type": "input", "name": ..., "value": ...}`.
- `{"type": "quit"}` ends the app normally. A crash, rubbish or an early exit goes home with the notice `"<name> stopped"`.
- An app that does not read its messages: waiting `move` inputs are added together; more than 256 KB waiting counts as frozen and it is stopped.
- `power_off` shows "Powering off", stops the app, sets `off` and calls `poweroff` once.
- A failing `show` is logged once and never stops the core.
- `step` waits exactly until the next deadline (controls, close, hello) or forever.

- [ ] **Step 1:** `helpers.py`: `FakeControls` (a list to push inputs into, `next_wakeup` returns `None`), `write_app(tmp_path, code) -> Manifest`, `make_core(tmp_path, *apps)`, and `run_until(core, condition, seconds=5)`, which calls `step(0.02)` and fails with the app's log on timeout. Test apps speak the protocol through `shuffy.core.protocol`, because the library comes later. The socket goes in a short folder from `tempfile.mkdtemp(prefix="shf", dir="/tmp")`, removed afterwards: Mac refuses socket paths over 104 bytes, and pytest's folders are longer.
- [ ] **Step 2:** Write the failing tests, each with a real app process.

```python
def test_app_gets_welcome_and_its_frame_is_shown()       # shown[-1] == the app's frame; it then gets frame_done
def test_inputs_reach_the_app_but_system_inputs_do_not() # app records inputs; push move, select, alt, home -> only the first three
def test_home_closes_a_polite_app()                      # gets "close", exits, front is None, home list shown
def test_home_kills_a_frozen_app()                       # app ignores close and SIGTERM: gone within 3 s, its child process too
def test_power_off_with_a_frozen_app()                   # off is True, poweroff called exactly once
def test_crash_goes_home_with_a_notice()                 # "Demo stopped" is the home notice; the traceback is in runner.log()
def test_exit_before_connecting_goes_home()              # app is `raise SystemExit(1)`
def test_rubbish_stops_the_app_not_the_core()            # random bytes; another app can be launched afterwards
def test_app_that_never_reads_is_stopped()               # 100000 select inputs; core stays responsive, app is stopped
def test_stranger_cannot_connect()                       # the test process connects itself: closed, front unchanged
def test_screen_failure_does_not_stop_the_core()         # show raises OSError; launching and power_off still work
def test_home_list_scrolls_and_selects()                 # 8 apps, move 5, select -> the sixth app is launched
def test_no_apps_installed()                             # home draws "No apps yet", select does nothing
def test_idle_core_does_not_spin()                       # step() returns only after wake() from another thread
```

- [ ] **Step 3:** Run them. Expected: import error.
- [ ] **Step 4:** Implement the three files with `selectors`. Home draws with Pillow: 5 rows, a filled bar on the chosen row, the notice on the last line until the next input.
- [ ] **Step 5:** Run the whole suite three times in a row. Expected: all pass each time. `make_core` remembers every process id it started and fails the test if one is still alive at the end.
- [ ] **Step 6:** Commit `feat: add core that runs apps as separate processes`.

### Task 5: App library

**Files:** Create `software/shuffy/sdk/__init__.py`, `sdk/app.py`, `sdk/screen.py`; modify `software/shuffy/__init__.py`. Test `software/tests/platform/test_sdk.py`.

**Interfaces:**
- Consumes: Task 1, and the environment of Task 4.
- Produces:
  - `class App`: decorators `on_move(fn(steps))`, `on_select(fn())`, `on(name)(fn(value))`, `on_tick(fps=30)(fn(dt))`, `on_draw(fn(screen))`, `on_close(fn())`; methods `redraw()`, `quit()`, `run()`, `background(fn, done=None)`; attributes `permissions: tuple[str, ...]`, `screen: Screen`
  - `class Screen`: `WIDTH = 128`, `HEIGHT = 64`, `image` (Pillow, mode `1`), `clear()`, `text(x, y, text, size=1, invert=False)`, `text_width(text, size=1) -> int`, `pixel(x, y, on=True)`, `line(x0, y0, x1, y1)`, `rect(x, y, w, h, fill=False, on=True)`, `circle(x, y, r, fill=False)`, `sprite(x, y, rows: list[str])` (`#` = on), `paste(x, y, image)`, `frame() -> bytes`
  - `shuffy.App` through a module `__getattr__`, so today's player still starts without Pillow being loaded by `import shuffy`

Behaviour: every callback runs on the main thread. The screen is cleared before `on_draw`. It draws after an input, a tick or `redraw()`, and only once the last frame is done. Inputs waiting in the socket are read together and `move` steps are added up. `dt` is at most 0.25 s. `background` runs `fn` in a thread and `done(result)` on the main thread; an error in `fn` is raised on the main thread, so it is not lost. Without `on_tick` the app sleeps until something happens. Without `SHUFFY_SOCKET`, `run()` ends with: `Start this app with: shuffy sim <folder>`.

- [ ] **Step 1:** Write the failing tests: `Screen` directly, `App` through a real core with the Task 4 helpers.

```python
def test_frame_layout():            # pixel(0,0) -> frame()[0] == 0x80; pixel(127,63) -> frame()[-1] == 0x01
def test_rect_uses_width_and_height():   # rect(10,10,3,2,fill=True) turns on exactly 6 pixels
def test_drawing_off_screen_is_harmless()
def test_text_the_font_cannot_draw():    # text(0,0,"é 漢 🎮") does not raise and draws something
def test_counter_app():             # on_move adds steps, drawn as text; push move 3, move -1 -> the frame showing 2
def test_fast_moves_are_added_up(): # on_draw sleeps 0.1 s; push 200 x move 1 -> total 200 within 2 s
def test_tick_rate():               # fps=30 for 1 s -> 20 to 35 ticks
def test_background_result_arrives_on_the_main_thread()
def test_background_error_ends_the_app():     # traceback in the log, home shows "stopped"
def test_quit_and_on_close():       # on_close runs for both quit() and home
def test_import_shuffy_does_not_load_pillow():  # in a fresh process: "PIL" not in sys.modules
```

- [ ] **Step 2:** Run them. Expected: import error.
- [ ] **Step 3:** Implement. Text uses Pillow's built-in bitmap font (`ImageFont.load_default_imagefont()` where it exists, else `load_default()`), 6x11 px, enlarged by whole numbers for `size`. Characters it lacks become `?`; accented letters it has stay.
- [ ] **Step 4:** Run the whole suite. Expected: pass.
- [ ] **Step 5:** Commit `feat: add Python app library`.

### Task 6: Menus and saved settings

**Files:** Create `software/shuffy/sdk/ui.py`, `sdk/data.py`; modify `sdk/app.py` (`app.ui`, `app.data`). Test `software/tests/platform/test_ui_data.py`.

**Interfaces:**
- Consumes: Task 5.
- Produces:
  - `app.ui.menu(title: str, items: list[str], chosen: Callable[[int], None])`, `app.ui.confirm(question: str, answered: Callable[[bool], None])`, `app.ui.message(text: str, done: Callable[[], None] | None = None)`, `app.ui.ask_text(title: str, entered: Callable[[str | None], None], start: str = "")`
  - `app.data.folder: Path`, `app.data.load(name: str, default)`, `app.data.save(name: str, value)`

While one of these is open it draws itself and takes `move` and `select`; the app's own handlers get neither. Ticks continue. One opened from a callback of another works. `confirm` starts on No. `ask_text` is a row of characters (a-z, A-Z, 0-9, space, symbols), then Delete, Done, Cancel; Cancel gives `None`; every printable ASCII character can be entered, because Wi-Fi passwords need them.

`save` writes JSON to a temporary file in the same folder, syncs it, then renames it. `load` returns `default` for a missing or damaged file. `name` must match `[A-Za-z0-9_-]+`.

- [ ] **Step 1:** Write the failing tests.

```python
def test_menu_move_select()              # move 2, select -> chosen(2); moving past the end stays on the last item
def test_long_menu_scrolls()             # 20 items, move 15: item 15 is on the drawn screen
def test_empty_menu()                    # raises ValueError
def test_app_handlers_wait_while_a_menu_is_open()
def test_confirm_starts_on_no()          # select at once -> answered(False)
def test_ask_text_reaches_every_ascii_character()
def test_ask_text_delete_and_cancel()    # Cancel -> None; Delete on empty text is harmless
def test_menu_opened_from_a_menu()
def test_save_and_load()
def test_failed_save_keeps_the_old_value(monkeypatch)   # os.replace raises OSError -> save raises, load gives the old value, no temporary file left
def test_damaged_file_gives_the_default()
def test_name_cannot_leave_the_folder()  # save("../x", 1) raises ValueError
```

- [ ] **Step 2:** Run them. Expected: attribute error.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the whole suite. Expected: pass.
- [ ] **Step 5:** Commit `feat: add menus, text entry and saved settings`.

### Task 7: Simulator and command

**Files:** Create `software/shuffy/sim/__init__.py`, `sim/server.py`, `sim/page.html`, `software/shuffy/cli.py`, `software/shuffy/template/shuffy.toml`, `template/main.py`. Test `software/tests/platform/test_sim_cli.py`.

**Interfaces:**
- Consumes: Tasks 2 to 6.
- Produces:
  - `class SimControls` (a `Controls`; `push(self, event: Input)` is safe from another thread)
  - `class SimServer`: `__init__(self, push: Callable[[Input], None], port: int = 8128)`, `show(self, frame: bytes)`, `log(self, line: str)`, `start(self)`, `stop(self)`, `url: str`
  - `main(argv: list[str] | None = None) -> int`: `shuffy sim <folder> [<folder> ...] [--port N] [--no-browser]`, `shuffy new <folder>`

Page: the screen enlarged with sharp pixels, buttons Home and Power, the app's log below. Mouse wheel over the screen and Left/Right or Up/Down = `move`; click on the screen, Enter or Space = `select`; Escape or Home button = `home`; Power button = `power_off`. A note says the final controls may differ. Works in light and dark, and on a phone-sized window.

Server: `GET /` the page; `GET /events` server-sent events (`frame` in base64, `log`), starting with the current frame; `POST /input` with JSON `{"name", "value"}`. Name must match `[a-z_]{1,20}`, value a whole number from -100 to 100. Requests whose `Host` is not `127.0.0.1` or `localhost` with the right port, or whose `Origin` is another site, get 403. A taken port: the next free one of the following 20.

`sim` with one app starts it directly; with several it shows the home list. App data goes to `~/.cache/shuffy-sim/`, the socket to a short temporary folder as in Task 4. Changing a file in the app folder restarts the app (checked once a second, simulator only). Ctrl+C stops everything. Problems in `shuffy.toml` are printed as one line, exit code 1, no traceback.

`new my-game` makes a working app with id `com.example.my-game` and name `my-game`; it refuses an existing folder that is not empty.

- [ ] **Step 1:** Write the failing tests.

```python
def test_new_makes_an_app_that_runs(tmp_path)        # main(["new", ...]) == 0; launching it shows a non-empty frame
def test_new_does_not_overwrite(tmp_path)            # exit code 1, files unchanged
def test_page_events_and_input()                     # over HTTP: first event is the current frame; POST move 2 -> Input("move", 2)
def test_reopened_page_gets_the_current_frame()
def test_bad_input_is_refused()                      # bad name, value 1000, not JSON -> 400, core still works
def test_other_sites_are_refused()                   # Origin: https://example.com -> 403; Host: evil.test -> 403
def test_taken_port_uses_the_next_one()
def test_listens_on_this_computer_only()             # bound address is 127.0.0.1
def test_broken_manifest_is_one_clear_line(capsys)
def test_folder_with_spaces()
def test_edit_restarts_the_app()
```

- [ ] **Step 2:** Run them. Expected: import error.
- [ ] **Step 3:** Implement with `http.server.ThreadingHTTPServer`. HTTP threads only touch `SimControls.push`, which calls `Core.wake()`.
- [ ] **Step 4:** Run the whole suite. Expected: pass.
- [ ] **Step 5:** Try it by hand in the built-in browser: `shuffy new`, `shuffy sim`, use every control, Home, Power, edit the file, close and reopen the page. No errors in the console.
- [ ] **Step 6:** Commit `feat: add simulator and shuffy command`.

### Task 8: Breakout and the first guide

**Files:** Create `software/apps/breakout/shuffy.toml`, `apps/breakout/main.py`, `apps/breakout/game.py`, `docs/apps/README.md`, `docs/apps/protocol.md`; modify `software/README.md` (one short section and a link). Test `software/tests/platform/test_breakout.py`.

**Interfaces:**
- Consumes: Tasks 5 to 7.
- Produces: `class Game`: `move(steps: int)`, `launch()`, `update(dt: float)`; attributes `bricks: set[tuple[int, int]]`, `lives: int`, `score: int`, `level: int`, `state: "ready" | "playing" | "over"`, `paddle_x: float`, `ball: tuple[float, float]`

`game.py` has no drawing and no library imports. 3 lives, 4 rows of 8 bricks, 10 points each, a new faster level when all are gone, best score kept with `app.data`. `select` launches the ball, and starts again after game over. Leaving the paddle's middle sends the ball off at an angle, so aiming is possible.

- [ ] **Step 1:** Write the failing tests.

```python
def test_paddle_stays_on_screen()          # move(1000), move(-1000)
def test_ball_never_leaves_or_skips_bricks()   # 10 minutes of play at dt=0.25 with a paddle that follows the ball: always inside the walls
def test_brick_gives_ten_points()
def test_missing_costs_a_life_then_game_over()  # three misses -> "over"
def test_new_level_is_faster()
def test_best_score_survives_a_restart()   # through the real core and app
def test_ball_cannot_get_stuck()           # never more than 20 s of play without touching the paddle
```

- [ ] **Step 2:** Run them. Expected: import error.
- [ ] **Step 3:** Implement. Move the ball in steps of at most 1 pixel.
- [ ] **Step 4:** Run the whole suite. Expected: pass.
- [ ] **Step 5:** Play it in the simulator: lose, win a level, go home, start again. Adjust speed by feel.
- [ ] **Step 6:** Write `docs/apps/README.md` (install, `shuffy new`, `shuffy sim`, every call of `App`, `Screen`, `ui`, `data` with one short example each) and `docs/apps/protocol.md` (all messages and byte layouts). Run every example. State that nothing has run on a real shuffy, that Python packages, radios, sound and files come later, and that the controls may change.
- [ ] **Step 7:** Measure the core on this computer: processor time while idle for 60 s, and frames per second with an app that draws as fast as it can. Write both in the commit message, as computer numbers, not Pi numbers.
- [ ] **Step 8:** Commit `feat: add Breakout and app developer guide`.

---

## Done when
- `shuffy sim software/apps/breakout` is playable in a browser.
- The whole suite passes on Python 3.11 and 3.14, on the Mac and on Linux (a virtual machine or a Pi, not Docker).
- Today's player and its tests are unchanged.
