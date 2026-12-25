# shuffy Music and Settings: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

Status: **waiting for the owner's review. Nothing built.** The app platform chat has agreed to the split.

**Goal:** In the simulator, the owner can pick music by playlist, artist or song, play it, and change every setting with the knob, against a pretend music player and pretend radios.

**Architecture:** Apps ask the core for things with numbered requests; the core runs each on a worker thread and answers. Behind the requests sit small services (music, volume, wifi, bluetooth, system). The simulator has pretend ones. The real ones (MPD, ALSA, NetworkManager, BlueZ) replace them later without a change to the apps.

**Tech stack:** Python 3.11+, Pillow, pytest.

**Spec:** `docs/superpowers/specs/2026-12-25-shuffy-controls-and-screens-design.md`, step 2 of its order of work. Also `2026-12-25-shuffy-app-platform-design.md` (permissions, volume).

## What the owner will see

```
 Music                  Artists                 > playing       30%
 --------------------   --------------------    A Song With A Rather
 Now playing            A                 12    Long Title
 Shuffle all            B                  8    Some Artist
 Playlists              C                 15    1:23 =====----- 3:45
 Artists                D                  3
 All songs              F                  9

 Settings               Wi-Fi
 --------------------   --------------------
 Bluetooth        off   *Home            ||||
 Wi-Fi           Home    Cafe (open)     |||
 Volume           30%    Far Away        |
 Start app      Music    Search again
 Device name  shuffy     Turn Wi-Fi off
```

**The owner asked on 2026-12-25** for Music to offer playlists, artists and all songs when it opens. That changes the approved design in one place: holding the knob in Music goes back one level (song, list, Music, menu), not straight to the menu. Three seconds still goes straight to the menu.

Decided here, for the owner to correct:
1. **Nothing plays until something is chosen.** After switching on, Music opens on its list with "Shuffle all" chosen, so one click plays everything, as today's player does by itself. If a song is loaded, "Now playing" is the first row and is chosen.
2. Choosing a song plays its list from there on, in order. Every list of songs has "Shuffle" as its first row. Artists and songs are sorted by name; a playlist keeps its own order.
3. Artists and All songs with more than 50 entries show first letters first, because a thousand songs are too many to turn through.
4. Playlists are made on a computer. Making or changing them on shuffy is not part of this. Neither are albums and search.
5. Music keeps playing in the menu and in other apps. It stops at power off. At the end of a list it stops.
6. "Previous" on the first song starts that song again.
7. The volume starts at 30 % after every start, as today. Bluetooth headphones have their own volume, starting at 20 % until the sound step works out a safe value.
8. Leaving a "Connecting..." screen stops the waiting, not the attempt. The list shows how it ended.
9. Hidden networks, networks that need a user name (school, office) and 64-digit keys are not supported. Such networks are listed as "not supported".
10. "Check for updates" only says whether there is one. It installs nothing.

## Global constraints
- Python 3.11 is the oldest version. No new dependencies. No Docker. No code may open GPIO24.
- Screen 128x64, one colour; letters 6x11, 21 on a line.
- The core never waits for a service: it sleeps when nothing happens, and `home` and `power_off` work while any request is running.
- Double and triple clicks only on Music's playing screen. In its lists a click acts at once.
- A message holds at most 64 KB, so long lists travel in pages of 50.
- Passwords are never printed, logged, put into an error text or saved by an app.
- Ordinary apps cannot rename the device, pair, forget or switch radios.
- `app.py`, `buttons.py`, `power.py`, `mpd.py` (today's player) and their tests stay unchanged.
- After each task the suite also runs on Linux in the app platform chat's virtual machine: `~/.cache/shuffy-vm/tool/run.sh <worktree>`, on the last commit, one run at a time.
- Nothing here is called working on hardware. Branch `controls-ui`, level with `main`; no merge or push without the owner's yes.

## Different from the platform design
- **Music goes through the core, not from the app straight to MPD. This changes the approved design and needs the owner's yes.** It must play on after the app has ended and stop before the power goes, both of which only the core can see to.
- The `music`, `volume` and `wifi` parts of the library are calls with an answer later (`done`, `failed`), like `app.background`.

## Split with the app platform chat (agreed)
| Here | There, later |
|---|---|
| Requests in the protocol, library calls, pretend services, both apps | Real services behind the same interface, installer, sandbox, hardware start program |

## Review focus
1. The app is left or killed while its request is still running: the late answer must not reach the next app. (Task 1)
2. A service that hangs: the knob, the menu and the 10 s power off still work. (Task 1)
3. 5000 songs: lists open at once, a fast turn past what has been fetched works, no message is too big. (Tasks 2, 3)
4. The knob is spun fast on the playing screen: no step is lost, the volume stays within 0 to 100. (Tasks 1, 4)
5. No songs, no playlists, an empty playlist, a song without title or artist, a title in Japanese, an unknown length. (Task 4)
6. A wrong password: a clear message, then typing again with the old text still there. (Task 5)

## Files
```
software/shuffy/core/services.py     what a service is; runs requests (Task 1)
software/shuffy/core/core.py         request, reply, event (Task 1), start app (Task 2)
software/shuffy/sdk/app.py           request, watch (Task 1)
software/shuffy/sdk/services.py      app.music, app.volume, app.wifi (Task 1)
software/shuffy/core/settings.py     what the core remembers; host_name (Task 2)
software/shuffy/sim/pretend.py       the pretend services (Task 2)
software/shuffy/cli.py, sim/         `shuffy sim` without a folder (Task 2)
software/shuffy/sdk/ui.py            menu position and leaving, long lists, busy (Task 3)
software/apps/music/                 (Task 4)
software/apps/settings/              (Tasks 5, 6)
docs/apps/README.md, protocol.md     with the task that adds each part
```
Tests go to `software/tests/platform/`: `test_services.py`, `test_pretend.py`, `test_music.py`, `test_settings_app.py`, and the existing `test_ui_data.py`, `test_sim_cli.py`, `test_core_knob.py`.

---

### Task 1: Requests

**Interfaces, produces:**
- Messages. App: `{"type": "request", "id": 7, "do": "wifi.join", "args": {...}}`. Core: `{"type": "reply", "id": 7, "ok": true, "result": ...}` or `{"type": "reply", "id": 7, "ok": false, "error": "Wrong password"}`. Changes nobody asked for: `{"type": "event", "name": "music", "value": {...}}`. The request `<service>.watch` answers with the state now; an event with the new state follows each change while the app is connected.
- `core/services.py`:
  - `class ServiceError(Exception)`: its text is shown to the user.
  - `class Call(NamedTuple)`: `run: Callable[[dict], object]`, `own: bool = False` (only for shuffy's own apps).
  - `class Service`: `name: str`, `permission: str | None`, `calls: dict[str, Call]`, `changed: Callable[[], None]` (set by the core, may be called from any thread), `state() -> dict`, `close()`.
  - `class Services(services: list[Service], wake: Callable[[], None])`: `request(token, do, args, allowed)`, `answers() -> list`, `close(seconds: float)`. One worker thread per service, so a Wi-Fi search never holds up the volume.
- `Core(..., services: list[Service] = (), own: Callable[[Manifest], bool] = lambda m: False)`. Whoever builds the app list decides what is `own`, by the folder an app lies in, never by its id or its `shuffy.toml`.
- `App.request(do, args=None, done=None, failed=None)`; without `failed` the error is shown with `ui.message`. `App.watch(service, changed)`: `changed(state)`.
- `app.music`: `toggle() next() previous()`, `list(what, id, first, done)`, `letters(what, done)`, `play(what, id=None, at=0, shuffle=False)`. `app.volume`: `change(steps)`; it has one request on the way at a time and adds up steps meanwhile. `app.wifi`: `scan(done, failed=None)`, `join(id, password=None, done=None, failed=None)`.

**Rules:** An unknown request, a missing permission or `own` without right is an `error` reply, and the app goes on. A request that is not well formed (id not a whole number, args not an object) stops the app like any bad message. At most 8 requests of an app may be open; more get "busy". They are dropped when the app ends. An unexpected exception in a service is logged without the arguments and answered with "Something went wrong". On power off `close(2.0)` runs before `poweroff()`, and power goes off even if it does not finish.

- [ ] **Step 1:** Write the failing tests, with a small test service whose calls can be held back.

```python
def test_request_gets_its_reply()               # two at once, answered in the other order: each done gets its own
def test_error_reaches_failed_or_a_message()
def test_watch_sends_state_and_changes()
def test_late_reply_does_not_reach_the_next_app()   # app A asks, home, app B starts, answer comes: B sees nothing
def test_hanging_service_blocks_nothing()       # menu, other service, home and power_off work; poweroff called within 3 s
def test_permission_and_own_calls()             # missing permission -> error; own call from an ordinary app -> error; app still runs
def test_bad_requests_stop_the_app()            # id "x", id True, args [1], no "do"
def test_too_many_requests_are_busy()
def test_crash_in_a_service_hides_the_arguments()   # password not in the reply, the log or the app's output
def test_volume_adds_up_steps()                 # 40 quick steps while one request waits -> sum of all sent steps is 40
```

- [ ] **Step 2:** Run `.venv/bin/python -m pytest -q -n 4 tests/platform/test_services.py`. Expected: fail, no module `services`.
- [ ] **Step 3:** Implement. Answers are put in a queue with the connection they belong to, then `wake()`; only the core's thread touches the socket. A different connection by then: dropped.
- [ ] **Step 4:** Describe the messages in `protocol.md` and the calls in `README.md`. Run the whole suite. Expected: pass.
- [ ] **Step 5:** Commit `feat: let apps ask the core for things`.

### Task 2: Pretend services and what the core remembers

**Interfaces**
- Consumes: Task 1.
- Produces, `core/settings.py`: `class Settings(folder: Path)` with `start_app: str | None` (default `"shuffy.music"`, None = menu) and `device_name: str` (default `"shuffy"`), saved through `sdk/data.py`, so power loss is safe; `host_name(name: str) -> str`.
- Produces, `sim/pretend.py`: `pretend_services(settings, apps, clock=time.monotonic, wait=time.sleep) -> list[Service]`. All calls and states:

| Service (permission) | Calls | State |
|---|---|---|
| `music` (`music`) | `list {what, id, first}` `letters {what}` `play {what, id, at, shuffle}` `toggle` `next` `previous` | `loaded, title, artist, playing, elapsed, duration` (texts may be `""`, duration may be `null`) |
| `volume` (`music`) | `change {steps}` | `percent, output` (`"wired"` or `"bluetooth"`) |
| `wifi` (`wifi`) | `scan` `join {id, password}`; own: `forget {id}` `power {on}` | `on, name, address` |
| `bluetooth` (none; all own) | `search` `connect {id}` `disconnect` `forget {id}` | `name` of the connected headphones or `null` |
| `system` (none; all own) | `apps` `start_app {id}` `rename {name}` `about` `check_update` | `name, host, start_app` |

  - `scan` gives at most 30 `{id, name, strength 1-4, secure, known, connected, supported}`, strongest first. `search` gives `{id, name, known, connected}`.
  - `what` is `playlists`, `artists`, `songs`, `playlist` or `artist`; the last two need the `id` from a list. `list` gives `{total, items: [{id, text}]}`, at most 50 from `first` on. `letters` (artists and songs only) gives `[{letter, count, first}]`; names that do not begin with A to Z are under `#`, accents do not matter (`É` is under `E`).
  - One step of volume is 2 %. The two outputs keep their own percent.
  - `rename` refuses names that are empty after trimming, longer than 20 or not printable.
- Pretend world: 120 songs of 20 to 40 s by 12 artists, three playlists (one empty), among the songs a 50-letter title, one without artist, one in Japanese, one without a known length. Wi-Fi: `Home` (password `shuffy123`), `Cafe` (open), `Far Away` (always fails: "No answer"), `School` (not supported). Headphones: `Pocket Buds`, `Big Cans`; `Lost Buds` never connects. Searching takes 2 s, connecting 1.5 s.
- `shuffy sim` without a folder starts the apps in `software/apps`. With one folder it opens that app, as today; with several, the start app. `own` is true only for the apps in that folder.

- [ ] **Step 1:** Write the failing tests, with a pretend clock and no waiting.

```python
def test_play_from_a_list()             # song 3 of an artist, next -> song 4; at the end it stops
def test_shuffle_plays_each_song_once()
def test_next_previous_and_song_end()   # previous after next -> the same song; on the first -> elapsed 0; end of a song -> next one and an event
def test_pages_and_letters()            # 5000 songs: every page fits into a message, letters add up to all, "first" points at the right song
def test_no_songs_and_empty_playlist()  # play -> ServiceError "No music yet", "This playlist is empty"
def test_volume_limits_and_outputs()    # 100 steps -> 100; -200 -> 0; connect headphones -> 20, disconnect -> the wired value again
def test_wifi_passwords()               # right, wrong, none; known network joins without one; forget
def test_bluetooth_connect_forget()
def test_host_name()                    # "CJ's Shuffy" -> "cjs-shuffy"; "Café 2" -> "cafe-2"; "!!!" -> "shuffy"; " -a- " -> "a"
def test_settings_survive_a_restart_and_a_broken_file()
def test_start_app_opens_after_boot()   # chosen app; None -> menu; an app that is gone -> menu
def test_only_our_folder_makes_an_app_our_own()     # id shuffy.settings in a temporary folder -> own calls refused
def test_sim_without_a_folder()
```

- [ ] **Step 2:** Run them. Expected: fail, no module `pretend`.
- [ ] **Step 3:** Implement. Say in `README.md` that the simulator makes no sound, and list the pretend networks and the password.
- [ ] **Step 4:** Run the whole suite. Expected: pass.
- [ ] **Step 5:** Commit `feat: pretend music and radios in the simulator`.

### Task 3: Additions to the ready-made screens

**Interfaces, produces:**
- `ui.menu(title, items, chosen, at=0, left=None)`: `at` is the row to start on; `left()` is called on back.
- `ui.long_menu(title, total, fetch, chosen, at=0, left=None, first_rows=())`: a list that is fetched in parts. `fetch(first, done)` is called when rows near the chosen one are missing, once per part; `done(texts)` fills them in. A row not here yet shows "..." and cannot be chosen. `first_rows` such as "Shuffle" come before the list; `chosen(number)` counts them too.
- Quick clicks are only waited for while they are wanted: the library sends `{"type": "clicks", "multi": bool}` when a ready-made screen opens over an app with double or triple handlers, and when the last one closes. The core passes it to `controls.multi` only while that app is in front.
- `ui.busy(text, left=None) -> Busy`: the text and "hold: leave" at the bottom. `Busy.close()` closes it, wherever it is in the pile, and does nothing if it is already gone. Move and clicks do nothing. Back closes it and calls `left()`.
- `ui.row(left, right="") -> str`: 21 letters, `right` at the right edge, `left` cut with `~` if needed.

- [ ] **Step 1:** Write the failing tests.

```python
def test_menu_starts_at_and_tells_when_left()   # at beyond the end -> last row
def test_long_menu_fetches_what_is_near()       # 5000 rows, move +3000 at once: two or three parts fetched, not sixty
def test_long_menu_row_not_here_cannot_be_chosen()
def test_answers_after_leaving_a_long_menu_are_ignored()
def test_clicks_are_instant_in_lists_and_wait_on_the_app()  # through a real core; back in the menu multi is off
def test_busy_ignores_clicks_and_closes()       # closing twice; closing under another screen; back calls left once
def test_row()                                  # ("Home", "|||") ; a 40-letter name ; right alone
```

- [ ] **Step 2:** Run them. Expected: fail. **Step 3:** Implement, add to `README.md` and `protocol.md`. **Step 4:** Whole suite. Expected: pass.
- [ ] **Step 5:** Commit `feat: long lists, busy screen and menus that remember their place`.

### Task 4: Music

**Files:** `software/apps/music/{shuffy.toml,main.py,library.py}`; id `shuffy.music`, permission `music`. `library.py` holds the lists, `main.py` the playing screen.

**Behaviour**
- Opens on the list "Music": Now playing (only if a song is loaded), Shuffle all, Playlists, Artists, All songs.
- Playlists, then its songs. Artists, by letter if more than 50, then the artist's songs. All songs, by letter if more than 50; a letter opens the whole list at its first song.
- Choosing a song or Shuffle plays it and opens the playing screen.
- Playing screen: click = toggle, double = next, triple = previous, turn = `volume.change`.
- Back: one level at a time, each list on the row it was left on. From "Now playing" back to "Music". From "Music" the app ends.
- Playing screen layout as drawn above: state and volume y 0, title on two lines y 13 and 24, artist y 37, times and bar y 52. `on_tick(fps=1)` moves the time on between events. No title: the file name; neither: "Unknown song". Unknown length: time without a bar. Bluetooth output: `BT` before the percent. Song over and nothing next: "stopped", a click plays the list again.
- Songs without an artist are under "Unknown artist", last in the list.
- No songs: "No music yet" and "Copy songs to the music folder". No playlists: "No playlists yet. Make them on a computer."

- [ ] **Step 1:** Write the failing tests, running the real app against a real core and the pretend services.

```python
def test_opens_on_the_list_and_nothing_plays()  # one click -> shuffled and playing
def test_now_playing_comes_first_when_a_song_is_loaded()    # leave, open again, click -> playing screen; paused stays paused
def test_playlist_artist_and_all_songs()        # each way down to a song; next stays inside that list
def test_letters_only_for_long_lists()          # 12 artists -> no letters, 120 songs -> letters; "M" opens at the first M
def test_back_goes_up_one_level_to_the_same_row()   # song -> list -> letters -> Music -> menu
def test_three_seconds_goes_straight_to_the_menu()  # and the music plays on
def test_clicks_do_what_was_asked()             # select, double, triple through KnobControls with real gaps
def test_fast_spin_reaches_the_volume()         # +100 steps -> 100 %, then -3 -> 94 %
def test_awkward_songs_and_empty_lists_draw()
def test_bar_moves_while_playing_only()
```

- [ ] **Step 2:** Run them. Expected: fail, no such app. **Step 3:** Implement.
- [ ] **Step 4:** Look at enlarged pictures of every state. Run the whole suite. Expected: pass.
- [ ] **Step 5:** Commit `feat: Music app with playlists, artists and songs`.

### Task 5: Settings, Bluetooth and Wi-Fi

**Files:** `software/apps/settings/{shuffy.toml,main.py,radios.py}`; id `shuffy.settings`, permissions `music`, `wifi`.

**Interfaces, produces:** `radios.WifiPage(app, left)` and `radios.BluetoothPage(app, left)`, each with `open()`; `left()` returns to the main list on the row it came from.

**Behaviour**
- Wi-Fi: "Searching..." then the list, connected one marked `*`, last rows "Search again" and "Turn Wi-Fi off". Off: one row, "Turn Wi-Fi on". Turning off and joining another network while connected ask first: "This ends connections to shuffy, SSH too."
- A network: known or open joins at once; secure asks for a password, 8 to 63 characters, checked before joining. Wrong password: message, then typing again starting with the old text. Connected or known: "Connect" / "Forget". Not supported: a message says so.
- Bluetooth: known headphones and "Find headphones". Search, choose, "Connecting...", then "Sound now comes from Pocket Buds." Connected: "Disconnect" / "Forget". Nothing found: "Nothing found. Put the headphones in pairing mode."
- Leaving a search or connection: its late answer opens nothing.

- [ ] **Step 1:** Write the failing tests, driving the real app by inputs.

```python
def test_join_with_password()           # typed with the keyboard; the main list then says Home
def test_wrong_password_types_again()   # the old text is still there; the password is in no output
def test_short_password_is_not_sent()
def test_leaving_a_search_stays_left()  # back during the search, answer arrives: still on the main list
def test_wifi_off_asks_first_and_on_again()
def test_forget_then_password_needed()
def test_unsupported_and_failing_networks()
def test_pair_connect_disconnect_forget()   # volume output changes with it
def test_lost_headphones_give_a_message()
```

- [ ] **Step 2:** Run them. Expected: fail. **Step 3:** Implement.
- [ ] **Step 4:** Look at enlarged pictures. Run the whole suite. Expected: pass.
- [ ] **Step 5:** Commit `feat: Settings with Wi-Fi and Bluetooth`.

### Task 6: Settings, the rest

**Files:** Modify `software/apps/settings/main.py`; create `device.py` beside it.

**Behaviour**
- Main list: Bluetooth, Wi-Fi, Volume, Start app, Device name, About, each with its value at the right.
- Volume: a large percent and a bar; turning changes it, click or back leaves. Names the output.
- Start app: "Menu" and every app except Settings; the present one is chosen on opening.
- Device name: typing (limit 20) starting with the present name, then "New address: cjs-shuffy.local. Save?" No goes back to typing.
- About: name, address, version, system, free storage, and "Check for updates".

- [ ] **Step 1:** Write the failing tests.

```python
def test_volume_page()                  # same percent in Music afterwards
def test_start_app_is_used_next_time()  # a new core with the same settings folder opens it
def test_rename_shows_the_address_first()   # No -> typing again; Yes -> saved, and the list shows it
def test_name_of_only_spaces_is_refused()
def test_about_and_update_check()       # nothing is asked for before the click
def test_back_from_every_page_returns_to_its_row()
```

- [ ] **Step 2:** Run them. Expected: fail. **Step 3:** Implement.
- [ ] **Step 4:** Run the whole suite. Expected: pass.
- [ ] **Step 5:** In the built-in browser, with `shuffy sim`: boot into Music; shuffle all; pause, next, previous, volume; a playlist, an artist, a song by its letter; back up to the menu; Settings; join `Home`, first with a wrong password; connect headphones and see the volume change; rename; set the start app and restart the simulator. No errors in the console.
- [ ] **Step 6:** Commit `feat: Settings for volume, start app, name and about`.

---

## Done when
- Everything the spec lists for Music and Settings works in the simulator, and the whole suite passes on the Mac and on Linux, today's player included.
- One independent review of the branch is done and its findings are dealt with.
- Next: the real services, together with step 3 of the platform design. They need a Pi to prove: BlueZ with bluez-alsa, its memory use, and a safe headphone volume. Playlists there are `.m3u` files that MPD reads.
