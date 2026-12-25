# shuffy controls, menu and typing: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In the simulator, shuffy starts with "Shuffy OS", shows a row of app tiles, and is worked entirely with one knob, typing included.

**Architecture:** `controls.py` turns knob movement into named inputs with a pure, clock-driven decoder. The core shows the splash, menu and countdown, and keeps `home` and `power_off` to itself. The keyboard is a plain model plus a draw function, used by `app.ui.ask_text`.

**Tech stack:** Python 3.11+, Pillow, pytest.

**Spec:** `docs/superpowers/specs/2026-12-25-shuffy-controls-and-screens-design.md` (step 1 of its order of work).

## Global constraints
- Python 3.11 is the oldest version. No new dependencies. No code may open GPIO24.
- Screen 128x64, one colour, `sdk/screen.py`; letters are 6x11.
- Holds: back 0.6 s, home 3 s, power off 10 s. Click gap 0.3 s from release to next press.
- `home` and `power_off` never reach an app.
- The core sleeps when nothing happens.
- Today's player (`app.py`, `buttons.py`, `power.py`) and its tests stay unchanged.
- Branch `controls-ui`. Its core is committed on `app-platform` and merged here. `sdk/app.py`, `sdk/ui.py`, `sim/` and `docs/apps` are still being written there: Task 5 starts only after they are committed and merged here. `ask_text` is left to this plan. Nothing is pushed.

## Review focus
1. The core was busy and polls late, after several hold times have passed: each hold still acts, once, in order. (Task 1)
2. A 3 s hold that starts in an app while Power was the last tile: goes to the menu, does not switch off. (Task 4)
3. The knob is released during the countdown: the menu comes back, nothing else happens. (Task 4)
4. A fast spin of many steps on a row that goes round, or past the ends of the menu. (Tasks 2, 3)
5. An icon that is missing, damaged or the wrong size: the app still shows, with its first letter. (Task 2)

## Files
```
software/shuffy/core/controls.py     replace KnobControls (Task 1)
software/shuffy/core/menu.py         tiles, splash, countdown; replaces home.py (Task 2)
software/shuffy/core/icons.py        built-in 24x24 pictures (Task 2)
software/shuffy/sdk/keyboard.py      typing (Task 3)
software/shuffy/manifest.py          optional icon (Task 2)
software/shuffy/core/core.py         uses all this (Task 4)
software/shuffy/sdk/app.py, ui.py    back, double, triple, ask_text (Task 5)
software/shuffy/sim/                 a knob to press and hold (Task 5)
```

---

### Task 1: The knob

**Files:** Modify `software/shuffy/core/controls.py`, `software/tests/platform/test_controls.py`.

**Interfaces:**
- Produces: `KnobControls(start_pressed: bool, now: float)` with `turned(steps)`, `button(pressed)`, `filenos()`, `poll(now) -> list[Input]`, `next_wakeup(now) -> float | None` as today, plus `multi: bool = False` and `held(now) -> float` (seconds of the current hold; 0.0 when up or when the press is the one that started shuffy). `multi` and `held` join the `Controls` protocol. Constants `BACK_S = 0.6`, `HOME_S = 3.0`, `OFF_S = 10.0`, `GAP_S = 0.3`. `SYSTEM` is unchanged.

- [ ] **Step 1:** Replace the stand-in's `alt` and 2 s tests; keep the rest and the helpers. Add:

```python
def test_click_is_instant_without_multi()   # press 0.1 s -> [select] from the poll that sees the release; two quick clicks -> two selects
def test_multi_click_waits()                # multi=True: one -> select after 0.3 s; two -> [double]; three -> [triple] at the third release; no select in between
def test_fourth_quick_click_starts_again()  # multi=True: four -> [triple], then [select]
def test_holds_in_order()                   # polled to 10 s: back at 0.6, home at 3, power_off at 10, once each; nothing on release
def test_late_poll_gives_every_hold()       # press at 1.0, next poll at 12.0 -> [back, home, power_off]
def test_click_then_hold()                  # multi=True: a click, then a hold within the gap -> [select, back]
def test_turning_while_pressed_is_ignored() # turned(3) while down -> no move, also not after release
def test_start_press_is_nothing_for_any_length()  # start_pressed, held 15 s -> [], held() == 0.0; the next click counts
def test_held()                             # 2.0 s into a press -> 2.0; after release -> 0.0
```

- [ ] **Step 2:** `cd software && python3 -m pytest tests/platform/test_controls.py`. Expected: the new tests fail.
- [ ] **Step 3:** Implement in `controls.py`, without `buttons.GestureDecoder` (it belongs to today's player). Turning `multi` off with a click waiting reports that click at the next poll.
- [ ] **Step 4:** Run the whole suite. Expected: pass.
- [ ] **Step 5:** Commit `feat: add final knob controls`.

### Task 2: Menu, splash and countdown

**Files:** Create `software/shuffy/core/menu.py`, `core/icons.py`; modify `software/shuffy/manifest.py`. Test `software/tests/platform/test_menu.py`, `test_manifest.py`.

**Interfaces:**
- Consumes: `Screen`, `Input`, `Manifest`.
- Produces:
  - `Manifest.icon: str | None = None` (last field). Only checked to be a file inside the app folder.
  - `menu_order(apps: list[Manifest]) -> list[Manifest]`: ids `shuffy.music`, `shuffy.apps`, `shuffy.settings` first, then by name, ignoring case
  - `POWER = "power"`
  - `class Menu`: `__init__(self, apps: list[Manifest])`, `chosen: int`, `notice: str`, `on_power: bool`, `input(self, event: Input) -> str | None` (app id on `select`; on Power sets the notice `Hold 3 s to power off` and returns None), `draw(self, held: float = 0.0) -> bytes` (`held` fills a bar under the Power tile, full at 3 s)
  - `splash() -> bytes`, `countdown(held: float) -> bytes`, `message(text: str) -> bytes`
  - `icons.ICONS: dict[str, list[str]]` for the three ids above and `POWER`, 24 rows of 24, `#` = lit

Layout: tiles 32x32, 40 apart, the chosen one centred at x 64, y 2 to 33, with a 2-pixel frame; name centred at y 38; notice or bar at y 52.

- [ ] **Step 1:** Write the failing tests.

```python
def test_order()                        # Zebra, shuffy.settings, apple, shuffy.music -> Music, Settings, apple, Zebra
def test_power_is_always_last()         # also with no apps at all, where it is the only tile
def test_row_has_ends()                 # move -100 -> 0; move 100 -> on_power
def test_select_gives_the_id()
def test_select_on_power_only_explains()
def test_notice_goes_with_the_next_input()
def test_chosen_tile_is_in_the_middle() # frame pixels lit around x 48..79 for the first, a middle and the last tile
def test_icon_is_drawn()
def test_bad_icon_shows_the_letter(tmp_path)  # missing, not a picture, 25x24, 10000x10000 -> no error, same picture as without icon
def test_power_bar_fills()              # held 0 < 1.5 < 3.0 lit pixels, 5.0 same as 3.0
def test_countdown_text()               # held 3.0 -> "off in 7"; 9.99 -> "off in 1"
def test_builtin_icons_are_24_by_24()
def test_icon_outside_the_folder_is_refused()   # ManifestError
```

- [ ] **Step 2:** Run them. Expected: import error.
- [ ] **Step 3:** Implement. Check an icon's size from its header before reading the pixels. Splash: `Shuffy OS` in size 2, centred.
- [ ] **Step 4:** Save splash, menu and countdown four times enlarged in the scratch folder and look at them. Run the whole suite. Expected: pass.
- [ ] **Step 5:** Commit `feat: add tile menu and splash`.

### Task 3: Typing

**Files:** Create `software/shuffy/sdk/keyboard.py`. Test `software/tests/platform/test_keyboard.py`.

**Interfaces:**
- Consumes: `Screen`.
- Produces: `class Keyboard`: `__init__(self, title: str, start: str = "", limit: int = 63)`, `text: str`, `input(self, name: str, value: int = 1) -> str | None` (`"done"`, `"cancel"` or None), `draw(self, screen: Screen)`.

Letter row: `abc def ghi jkl mno pqrs tuv wxyz 01234 56789 space ABC #+= Done`. Symbol row: `.,-_@` `!?:;` `` '"` `` `()[]{}` `<>/\|` `#$%&` `*+=~^` `abc` `Done`, where that last `abc` returns to letters. Both go round. Characters inside a group go round too and start at the first.

- [ ] **Step 1:** Write the failing tests.

```python
def test_type_hello()               # by turning and clicking only -> text == "hello"
def test_every_ascii_character()    # each of chr(32)..chr(126) can be typed
def test_row_stays_on_the_group()   # after "h", two clicks -> "hg"
def test_done_is_one_step_left()    # move -1, select -> "done"
def test_goes_round_with_big_steps()    # move 14 * 50 + 1 is the same as move 1
def test_capitals()                 # ABC once: "Ab"; twice: "AB"; three times: "ab"
def test_back_steps()               # in a group -> groups, text kept; then deletes one; empty -> "cancel"
def test_limit()                    # at 63 characters another one is ignored; back still deletes
def test_other_inputs_are_ignored() # double, triple
def test_long_text_shows_its_end()  # 60 characters: the picture changes with the last one
def test_draws_in_every_state()     # both rows, every group open, capitals: no error, inside the screen
```

- [ ] **Step 2:** Run them. Expected: import error.
- [ ] **Step 3:** Implement. Title y 0, text y 13 with a cursor, group row y 30 with the chosen group centred and inverted, characters y 46.
- [ ] **Step 4:** Look at enlarged pictures as in Task 2. Run the whole suite. Expected: pass.
- [ ] **Step 5:** Commit `feat: add knob typing`.

### Task 4: Into the core

**Files:** Modify `software/shuffy/core/core.py`, `software/tests/platform/test_core.py`, `helpers.py`; delete `core/home.py`.

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces: `Core(..., boot: str | None = None)` (app id to open after the splash); `Core.menu`; `SPLASH_S = 1.5`. `hello` may carry `"multi": true`; the core sets `controls.multi` to it while that app is in front, else False.

Behaviour: during the splash only `power_off` acts. `back` goes to the app in front, or to the menu if the app has not said hello yet; in the menu it does nothing, except that on Power it arms the 3 s. `home` switches off if armed. From 3 s of holding the countdown replaces the menu, redrawn once per second shown; release brings the menu back.

- [ ] **Step 1:** Write the failing tests, with a pretend clock where time matters.

```python
def test_splash_then_boot_app()             # splash first; after 1.5 s the app starts; splash stays until its first frame
def test_splash_then_menu_without_boot_app()  # also when the boot id is not installed
def test_inputs_during_the_splash_do_nothing()
def test_back_reaches_the_app()
def test_back_leaves_an_app_that_has_not_connected()
def test_home_leaves_an_app_that_ignores_back()
def test_hold_on_power_tile_switches_off()  # back, home -> poweroff called once
def test_hold_from_an_app_does_not_switch_off_at_3_s()   # Power was the last tile
def test_10_s_switches_off_anywhere()       # app in front, frozen app, menu
def test_countdown_and_release()
def test_multi_only_for_the_app_that_asked()    # True while it is in front, False in the menu
def test_multi_must_be_true_or_false()      # "multi": 5 -> the app is stopped
```

- [ ] **Step 2:** Run them. Expected: fail.
- [ ] **Step 3:** Implement; move the existing home-list tests to the menu.
- [ ] **Step 4:** Run the whole suite. Expected: pass.
- [ ] **Step 5:** Commit `feat: use the knob, menu and splash in the core`.

### Task 5: Into the library and simulator

**Files:** Modify `software/shuffy/sdk/app.py`, `sdk/ui.py`, `sim/server.py`, `sim/page.html`, `docs/apps/README.md`, `docs/apps/protocol.md` and their tests. Starts after `app-platform` has committed them.

**Interfaces:**
- Consumes: Tasks 3 and 4.
- Produces: `@app.on_double`, `@app.on_triple`, `@app.on_back` (return True to stay; otherwise the app ends); `hello` sends `multi` when a double or triple handler exists; `ask_text(title, entered, start="", limit=63)` uses `Keyboard`, cancel gives None; `back` closes `menu` and `message`, and answers `confirm` with False.
- The simulator sends the knob's real state: `POST /knob` with `{"pressed": bool}` or `{"steps": int}` (-100 to 100), fed to `KnobControls`, so holds are timed by the real code. Space, Enter or the mouse button on the drawn knob = press; wheel or arrow keys = turn. Losing the window's focus, or the page, releases the knob.

- [ ] **Step 1:** Write the failing tests.

```python
def test_back_ends_a_simple_app()
def test_on_back_can_stay()
def test_double_and_triple_handlers()       # and hello carries multi only then
def test_back_closes_a_menu_not_the_app()
def test_back_answers_no()
def test_ask_text_types_and_cancels()       # through a real core
def test_knob_over_http_holds()             # pressed true, 0.7 s, false -> back
def test_closed_page_releases_the_knob()
def test_bad_knob_input_is_refused()        # steps 1000, pressed "yes" -> 400
```

- [ ] **Step 2:** Run them. Expected: fail.
- [ ] **Step 3:** Implement and update both guides.
- [ ] **Step 4:** Run the whole suite. Expected: pass.
- [ ] **Step 5:** In the built-in browser: splash, tiles, start an app, back, 3 s, 10 s with countdown, Power tile, and type `Hello-42!`. No errors in the console.
- [ ] **Step 6:** Commit `feat: knob in the app library and simulator`.

---

## Done when
- Everything in the spec's Controls, Boot, Menu and Typing sections works in the simulator.
- The whole suite passes, today's player included.
- Next plan: Music and Settings screens.
