# shuffy app installer: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

Status: **waiting for the owner's review. Nothing built.**

**Goal:** Anyone can turn an app into one file, and install, update and remove apps with one command or on shuffy's Apps screen, without a bad app or a power cut ever breaking what is already installed.

**Architecture:** One installer does the checking, downloading and switching. The `shuffy` command and the Apps screen both use it. Each installed version has its own folder; a link says which one counts, and moving that link is the only step that changes anything.

**Tech stack:** Python 3.11+, standard library, and `pip` for apps that need Python packages. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-25-shuffy-app-platform-design.md`, sections "Running an app", "Packages", "The `shuffy` command"; step 2 of its order of work.

## What it looks like

```
$ shuffy install github.com/someone/snake
Snake 1.2.0   from github.com/someone/snake
  Nobody has checked this app.
  It may:  play sounds, use the internet
Install it? [y/N] y
Snake 1.2.0 is installed.

$ shuffy list
Breakout  1.0.0   comes with shuffy
Snake     1.2.0   github.com/someone/snake

 Apps                   Snake 1.2.0
 --------------------   --------------------
 Get apps               Eat and grow.
 Updates                May: play sounds
 Snake        1.2.0     > Install
```

## Decided here, for the owner to correct
1. **On your computer, `shuffy install` installs into the simulator.** So everything can be tried without a shuffy. On the device it is `sudo shuffy install`.
2. **The app list starts empty** and lives in this repository, so it works only once the repository is pushed. Breakout comes with shuffy and is not in it.
3. **An app from a link is not checked by anyone**, and says so before installing. On a computer there is also no sandbox: there, an app can do whatever you can. That is said too.
4. **An app keeps its saved data when it is updated.** If an app with the same id comes from somewhere else, it would get that data as well, so this is asked separately.
5. Limits: 50 MB to download, 200 MB and 5000 files unpacked.
6. A link to GitHub installs the current code of the main branch.
7. **Moved to step 4**, because they need a real device: `push` (copy to a shuffy and start it), `uninstall` (remove shuffy itself), `update --system`.

## Global constraints
- Python 3.11 is the oldest version. No Docker. No code may open GPIO24. Mac and Linux.
- **Nothing from a package runs while it is installed.** Python packages only ready-built (`--only-binary :all:`), and pip always as `python -I -m pip install --isolated`: without `-I`, a file `pip.py` in the current folder runs instead of pip (tried on 2026-12-25).
- Downloads only over `https`, also after a redirect. Plain `http` only to 127.0.0.1.
- A failure at any point (power, network, full disk, Ctrl+C) leaves the old version working.
- Ids beginning with `shuffy.` and ids of apps that come with shuffy are refused. The installer never writes to the folder of those apps. Which app is shuffy's own is decided by that folder, never by its id.
- Updates are looked for only when asked.
- Requests to other computers carry no user name, device name or e-mail address; User-Agent is `shuffy`.
- `app.py`, `install.sh` and `shuffy.service` (today's player) stay unchanged.
- Branch `app-platform`, one commit per task, only named files, never `git add -A`. No push. After each task the suite runs on the Mac and with `~/.cache/shuffy-vm/tool/run.sh <worktree>` on Linux.

## Working with the controls chat
Its plan (`2026-12-25-shuffy-music-and-settings.md`, branch `controls-ui`) changes `core.py`, `sdk/`, `sim/` and `cli.py`.
- **Tasks 1 to 4 do not depend on it.** They add new files; `cli.py` only gets its new commands. Tell that chat before Task 4.
- **Task 5** changes `core.py` and `sim/__init__.py`: tell it first, and start from its newest commit.
- **Task 6** needs its Task 1 (requests), Task 2 (`shuffy sim` without a folder) and Task 3 (`ui.long_menu`, `ui.busy`). If the owner does not approve that plan, Task 6 waits; the command works without it.

## Review focus
1. Power goes at any moment of an install or update: the old or the new version starts, never a mixture. (Task 2)
2. A package made to do harm: paths out of its folder, links, a tiny file that unpacks to gigabytes. (Task 1)
3. The network drops halfway, the file is not the promised one, the disk is full: a clear sentence, nothing changed. (Task 3)
4. An app with the same id from another place takes over saved data. (Task 4)
5. The app is open while it is updated or removed. (Task 5)
6. Two installs at once, by command and on the screen. (Tasks 2, 6)

## Files

```
software/shuffy/package.py           folder to one file and back, with all checks (Task 1)
software/shuffy/manifest.py          package names, "needs a newer shuffy", permissions in words (Task 1), packages (Task 2)
software/shuffy/store.py             what is installed; switching versions (Task 2)
software/shuffy/fetch.py             downloads, app list, Python packages (Task 3)
software/shuffy/installer.py         puts these together (Task 4)
software/shuffy/commands.py          install, remove, list, update, pack (Task 4); run, logs, status (Task 5)
software/shuffy/cli.py               only the new command names (Task 4)
software/shuffy/core/runner.py       an app finds its Python packages (Task 3)
software/shuffy/core/command.py      how the command talks to a running shuffy (Task 5)
software/shuffy/core/core.py         post, set_apps (Task 5)
software/apps/apps/                  the Apps screen (Task 6)
catalog/index.json                   the app list, empty (Task 4)
docs/apps/publishing.md              how to share an app (Task 4)
```

Where installed apps are, `<root>`: `/var/lib/shuffy` if the file `/etc/shuffy-device` exists (step 4 creates it), else `~/.cache/shuffy-sim/installed`. The variable `SHUFFY_ROOT` overrides both, for tests.

```
<root>/apps/<id>            a link to the version that counts
<root>/store/<random>/      one version:  app/   packages/   installed.json
<root>/lock
```

Saved data is never in `<root>/apps` or `<root>/store`: in the simulator it stays in `~/.cache/shuffy-sim/<id>` as today, on the device it is `/var/lib/shuffy/data/<id>`. `Installer` is told the folder. (Tried on 2026-12-25: with both in `apps/<id>` an app saves into its installed version, and the next update loses it.)

---

### Task 1: One file from a folder, and back

**Files:** Create `shuffy/package.py`. Change `shuffy/manifest.py`. Test `tests/platform/test_package.py`, `test_manifest.py`.

**Interfaces, produces:**
- `class PackageError(ValueError)`: its text is for the user.
- `pack(folder: Path) -> bytes`: a zip with `shuffy.toml` at the top. Files sorted, all with the same date, so the same folder always gives the same bytes. Left out: names beginning with a dot, `__pycache__`. A symbolic link is an error.
- `unpack(file: Path, into: Path) -> Manifest`: `into` must not exist. `shuffy.toml` may be at the top or in the only top folder, as in GitHub's zips.
- `MAX_DOWNLOAD = 50_000_000`, `MAX_UNPACKED = 200_000_000`, `MAX_FILES = 5000`
- `manifest.PERMISSION_WORDS: dict[str, str]`: `sound` "play sounds", `music` "control the music", `network` "use the internet", `wifi` "change the Wi-Fi", `bluetooth` "use Bluetooth", `files` "read your files", `files-write` "change your files".
- `load_manifest`: an `api` above ours says `this app needs a newer shuffy`. Each entry of `requires` must be a package name with optional versions, such as `requests>=2.31,<3`; options, links and paths are errors.

**Rules for `unpack`:** Bytes are counted while unpacking, never taken from the zip's own table. Refused: absolute paths, `..`, backslashes, a colon, control characters, links and other special files, encrypted files, two names that differ only in capitals. Files get mode 644, or 755 if the zip says executable or if it is the `run` program and not `.py`. On any error `into` is gone again.

- [ ] **Step 1:** Write the failing tests.

```python
def test_pack_and_unpack_give_the_same_app()
def test_pack_twice_gives_the_same_bytes()
def test_pack_leaves_out_hidden_and_cache_files()
def test_unpack_accepts_a_github_zip()              # everything inside "name-1a2b3c/"
@pytest.mark.parametrize("name", ["/etc/x", "../x", "a/../../x", "a\\x", "C:x", "a\x01"])
def test_paths_that_leave_the_folder_are_refused(name)      # and nothing exists outside or inside `into`
def test_links_devices_and_encrypted_files_are_refused()
def test_same_name_in_capitals_is_refused()
def test_small_file_that_unpacks_to_gigabytes_stops_early()   # table says 10 bytes, content is 300 MB
def test_too_many_files()
def test_not_a_zip_and_a_cut_off_zip()              # PackageError, no traceback
def test_program_becomes_executable()
def test_newer_api_says_so()
@pytest.mark.parametrize("bad", ["--index-url=http://x", "-e .", "x @ https://y", "git+https://y", "./x", ""])
def test_requires_takes_only_names_and_versions(bad)
```

- [ ] **Step 2:** Run `.venv/bin/python -m pytest -q -n 4 tests/platform/test_package.py tests/platform/test_manifest.py`. Expected: fail, no module `package`.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the whole suite. Expected: pass.
- [ ] **Step 5:** Commit `feat: pack an app into one file and unpack it safely`.

### Task 2: Keeping installed apps

**Files:** Create `shuffy/store.py`. Change `shuffy/manifest.py`. Test `tests/platform/test_store.py`.

**Interfaces**
- Consumes: `Manifest`, `load_manifest`.
- Produces:
  - `@dataclass(frozen=True) class Installed`: `manifest: Manifest`, `source: str` (`"catalog"`, a link, or `"file"`).
  - `Manifest.packages: Path | None = None`: only `Store` sets it, to `store/<random>/packages` if that exists. A developer's folder that happens to lie beside one called `packages` is not affected.
  - `class Busy(Exception)`
  - `class Store(root: Path)`: `apps() -> list[Installed]`, `get(app_id) -> Installed | None`, `changing()` (context manager; `Busy` if another process or thread is changing something), and inside it `new_place() -> Path`, `switch(place: Path, source: str) -> Installed`, `remove(app_id)`.
  - `default_root() -> Path`

**Rules:** `switch` writes `installed.json`, calls `os.sync()`, then replaces the link in one step with `os.replace`. `changing()` first deletes every folder in `store/` that no link points to, so leftovers of a power cut go away, and a version just replaced stays until the next change because its app may still be open. An installed app that cannot be read is left out of `apps()` with a line in the log; the others still work. The lock is `flock`, which ends with the process.

- [ ] **Step 1:** Write the failing tests.

```python
def test_install_update_remove()
def test_killed_at_any_moment_leaves_old_or_new()
    # a child process updates 1.0.0 to 2.0.0 and is killed (SIGKILL) after 0, 1, 2, ... file operations:
    # the app always loads, with all files of one version; the next change leaves no extra folder
def test_two_changes_at_once()                  # second process -> Busy; after kill -9 of the first -> free
def test_replaced_version_stays_until_the_next_change()
def test_broken_app_does_not_hide_the_others()  # no toml; link to nowhere; installed.json is rubbish
def test_no_right_to_write()                    # PermissionError before anything has changed
```

- [ ] **Step 2:** Run them. Expected: fail, no module `store`.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the whole suite. Expected: pass.
- [ ] **Step 5:** Commit `feat: keep installed apps so that a power cut cannot break them`.

### Task 3: Downloads, the app list and Python packages

**Files:** Create `shuffy/fetch.py`. Change `shuffy/core/runner.py`, `pyproject.toml` (`pip` in the `dev` extra). Test `tests/platform/test_fetch.py`, `test_core.py`.

**Interfaces, produces:**
- `class FetchError(Exception)`: its text is for the user.
- `download(url: str, to: Path, limit: int, sha256: str | None = None, progress: Callable[[int], None] = ...)`
- `github_zip(link: str) -> str | None`: `github.com/someone/snake`, with or without `https://` and a slash at the end, gives `https://github.com/someone/snake/archive/HEAD.zip`; anything else `None`.
- `@dataclass(frozen=True) class Entry`: `id, name, version, summary, author, url, sha256, size, permissions, api`; `usable: bool` (false if it needs a newer shuffy).
- `load_catalog(where: str | None = None) -> list[Entry]`; default `https://raw.githubusercontent.com/CJBrandi/shuffy/main/catalog/index.json`, or the variable `SHUFFY_CATALOG` (address or file).
- `get_packages(requires: tuple[str, ...], into: Path)`; an empty `requires` does nothing.
- `ProcessRunner.start` puts `manifest.packages` on `PYTHONPATH`, after shuffy's own library, if it is set.

**Rules:** 20 s without data ends a download; the limit counts received bytes. `index.json` is `{"version": 1, "apps": [...]}`, at most 1 MB. An entry with something missing or wrong is skipped with a line in the log, so one mistake does not empty the list. Texts shown to a user are cut to one line without control characters. If pip fails, the user sees one sentence (`This app needs "x", which is not available ready-built for this computer`, or `No connection`), and pip's own output goes to the log.

- [ ] **Step 1:** Write the failing tests, against a small web server on 127.0.0.1 and hand-made wheels with `--no-index --find-links`. No test uses the internet.

```python
def test_download_checks_size_and_checksum()
def test_download_that_stops_halfway()          # FetchError, no file left
def test_download_without_end_stops_at_the_limit()
def test_only_https()                           # http, file, ftp; and https that redirects to http
def test_full_disk()                            # OSError ENOSPC while writing -> "The disk is full"
def test_github_links()
def test_catalog_skips_wrong_entries()
def test_no_connection()                        # port nobody listens on
def test_packages_are_installed_and_found_by_the_app()   # through the real core
def test_source_packages_are_refused_and_do_not_run()    # setup.py would create a file: it does not exist
def test_pip_py_in_the_current_folder_does_not_run()
def test_app_cannot_replace_the_shuffy_library()         # a package called shuffy
```

- [ ] **Step 2:** Add `python3-pip` to `~/.cache/shuffy-vm/tool/prepare.sh` and prepare the disk again; add `pip` to both test environments. Run the tests. Expected: fail, no module `fetch`.
- [ ] **Step 3:** Implement with `urllib.request`.
- [ ] **Step 4:** Run the whole suite. Expected: pass, none of these skipped.
- [ ] **Step 5:** Once by hand: `github_zip` and `download` with a small public repository.
- [ ] **Step 6:** Commit `feat: download apps, the app list and Python packages`.

### Task 4: The installer and its commands

**Files:** Create `shuffy/installer.py`, `shuffy/commands.py`, `catalog/index.json` (`{"version": 1, "apps": []}`), `docs/apps/publishing.md`. Change `shuffy/cli.py`, `docs/apps/README.md`. Test `tests/platform/test_installer.py`, `test_commands.py`, `test_docs.py`.

**Interfaces**
- Consumes: Tasks 1 to 3.
- Produces:
  - `@dataclass(frozen=True) class Offer`: `manifest`, `source`, `old: Installed | None`, `new_permissions: tuple[str, ...]`, `takes_over: bool` (same id, other source), `checked: bool` (from the app list).
  - `class Installer(store: Store, system: Path, data: Path, catalog: str | None = None)`: `look(what: str, progress=...) -> Offer` (downloads and checks, changes nothing), `install(offer) -> Installed`, `remove(app_id: str, data: bool)`, `updates() -> list[Offer]`, `installed() -> list[Installed]` (with shuffy's own, source `"system"`), `changed: Callable[[], None]` (called after each change; waits until a removed app has ended).
- Commands: `install <what> [--yes]`, `remove <app> [--yes] [--delete-data | --keep-data]`, `list`, `update [<app>] [--yes]`, `pack <folder> [-o file]`.

**Rules**
- `<what>` is tried in this order: a folder or file that exists; `github.com/...`; `https://...`; a name in the app list. An app is named by its id, the last part of its id or its name, in any capitals; if two fit, both ids are shown and nothing happens.
- From the app list, the downloaded id, version and permissions must be those of the entry.
- `update` looks where the app came from, never elsewhere, and takes only newer versions (numbers compared as numbers: 1.10.0 is newer than 1.9.0). It asks again only if the app wants more than before. Apps installed from a file are listed as "installed from a file". One app that fails does not stop the others; the exit code is then 1.
- `install` may put in the same or an older version; the question says `1.2.0 replaces 1.3.0`.
- Without a terminal and without `--yes` nothing is installed or removed. `--yes` never answers the `takes_over` question: remove the old app first.
- No right to write: `Run it with sudo`. No traceback for anything a user can cause. Ctrl+C: "Nothing was changed."
- `pack` writes `<last part of id>-<version>.zip` and prints the finished entry for the app list, with size, checksum and an empty `url` and `summary` to fill in.

- [ ] **Step 1:** Tell the controls chat that `cli.py` gets new commands. Write the failing tests.

```python
def test_install_from_folder_file_link_and_list()
def test_look_changes_nothing()
def test_reserved_ids_are_refused()                 # shuffy.x; id of an app in the system folder
def test_list_entry_must_match_the_app()            # other version, more permissions, other checksum
def test_update_asks_only_for_more_permissions()
def test_update_compares_numbers()
def test_update_goes_on_after_a_failure()
def test_same_id_from_another_source_is_asked_even_with_yes()
def test_data_survives_an_update_and_remove_asks()     # and nothing was saved inside the installed version
def test_two_apps_with_the_same_name()
def test_no_terminal_changes_nothing()
def test_ctrl_c_changes_nothing()
def test_pack_prints_an_entry_that_installs()       # put into a list with its address: install works
def test_messages_are_one_or_two_lines()            # every error above: no "Traceback"
```

- [ ] **Step 2:** Run them. Expected: fail, no module `installer`.
- [ ] **Step 3:** Implement. `cli.py` only parses and calls `commands`.
- [ ] **Step 4:** Write `publishing.md`: pack, put the file in a GitHub release, add the entry by pull request, what is looked at there. It must say that links to source code are not allowed in the list, because GitHub may change those files' bytes, and that the list works only once the repository is public with it.
- [ ] **Step 5:** Run the whole suite. Expected: pass. By hand: `shuffy new`, `pack`, `install`, `list`, `remove` in a temporary `SHUFFY_ROOT`.
- [ ] **Step 6:** Commit `feat: install, update and remove apps with one command`.

### Task 5: A running shuffy notices

**Files:** Create `shuffy/core/command.py`. Change `shuffy/core/core.py`, `shuffy/sim/__init__.py`, `shuffy/commands.py`. Test `tests/platform/test_command_socket.py`, `test_core.py`, `test_sim_cli.py`.

**Interfaces**
- Consumes: `Store`, `Installer.changed`.
- Produces:
  - `Core.post(fn: Callable[[], None])`: from any thread; `fn` runs on the core's thread at its next step.
  - `Core.set_apps(apps: list[Manifest], done: Callable[[], None] = ...)`: the menu keeps its place. If the app in front is gone or has another folder now, it is closed as by `home`, and the menu says "Snake was updated" or "Snake was removed". `done` is called when it has ended.
  - `find_apps(system: Path, store: Store) -> list[Manifest]` in `store.py`: shuffy's own first; an app with the id of one of those is left out.
  - `core/command.py`: `class CommandServer(path: Path, core: Core, runner, reload: Callable[[], list[Manifest]])` with `start()`, `stop()`; `ask(path: Path, do: str, app: str | None = None) -> dict | None` (`None` if no shuffy is running).
  - Commands `run <app>`, `logs [<app>]`, `status`.
- Messages, one line of JSON each way: `{"do": "apps_changed" | "run" | "logs" | "status", "app": "..."}`; `{"ok": true, ...}` or `{"ok": false, "error": "..."}`.

**Rules:** The socket is `/run/shuffy/command.sock` on the device and `<root>/command.sock` in the simulator, mode 600 until step 4 gives it a group. Apps must not reach it; the app socket stays a separate one. If the path is too long for the system (104 bytes on a Mac), the simulator says so and goes on without it. A client that sends nothing is dropped after 2 s and holds up nobody. `logs` gives the last 200 lines of the last run. Data is deleted only after `apps_changed` has answered, or the ending app would write it again.

- [ ] **Step 1:** Tell the controls chat; merge its newest commit. Write the failing tests.

```python
def test_set_apps_keeps_the_place_in_the_menu()
def test_updated_app_in_front_saves_and_closes()
def test_removed_app_in_front_and_its_data()        # saves in on_close; afterwards the data folder is gone
def test_set_apps_while_an_app_is_starting_or_ending()
def test_install_while_the_simulator_runs()         # real processes: the tile appears, `run` opens it, `logs` shows its line
def test_no_shuffy_running()                        # install works, status says so
def test_silent_or_rude_client_blocks_nothing()     # no line, half a line, 10 MB, rubbish: core and next client go on
def test_two_simulators()                           # the second one runs without the socket and says so
```

- [ ] **Step 2:** Run them. Expected: fail.
- [ ] **Step 3:** Implement. `shuffy sim` without a folder also shows installed apps.
- [ ] **Step 4:** Run the whole suite. Expected: pass. By hand: install Breakout's copy under another id while the simulator is open, play it, update it while it is open, remove it.
- [ ] **Step 5:** Commit `feat: a running shuffy notices new, changed and removed apps`.

### Task 6: The Apps screen

**Files:** Create `software/apps/apps/{shuffy.toml,main.py,icon.png}` (id `shuffy.apps`), `shuffy/core/app_service.py`. Change `shuffy/sim/__init__.py`, `docs/apps/README.md`. Test `tests/platform/test_apps_screen.py`.

**Interfaces**
- Consumes: `Installer`; from the controls chat `Service`, `Call`, `ServiceError`, `App.request`, `App.watch`, `ui.long_menu`, `ui.busy`.
- Produces: `class AppService(installer: Installer) -> Service`, name `apps`, every call only for shuffy's own apps:

| Call | Result |
|---|---|
| `catalog {first}` | `{total, items: [{id, name, version, installed, usable}]}`, at most 50; `first` 0 loads the list again |
| `look {id}` | `{name, version, summary, author, words, new_words, size}` |
| `install {id, version}` | done when installed; refused if the version is no longer the one looked at |
| `installed {first}` | `{total, items: [{id, name, version, source}]}`, at most 50, without shuffy's own |
| `updates` | `[{id, name, version, new_words}]` |
| `remove {id, data}` | |

  State: `{"busy": "" or name, "step": "" or "Downloading 40%" or "Installing"}`.

**What the user can do:** Get apps, one app's page, install. Updates, one or all. Installed apps, one app's page, update, remove, then "Delete its saved data too?". Holding goes back one level. Leaving during an install does not stop it; opening Apps again shows the step it has reached. Links cannot be typed here.

- [ ] **Step 1:** Write the failing tests, with an app list on 127.0.0.1.

```python
def test_install_with_the_knob_only()           # from Apps to the new tile in the menu
def test_empty_list_and_no_connection()         # "No apps yet", "No connection"; back works
def test_leaving_during_an_install()            # it finishes; Apps shows the step when opened again
def test_update_that_wants_more_asks()
def test_remove_with_and_without_data()
def test_command_and_screen_at_once()           # the later one gets "Another install is running"
def test_ordinary_app_cannot_install()          # request from another app -> error
def test_power_off_during_an_install()          # off within 3 s; afterwards old or new version, never a mixture
def test_long_names_and_other_scripts()         # Japanese name, 20 wide letters: rows stay on the screen
```

- [ ] **Step 2:** Run them. Expected: fail.
- [ ] **Step 3:** Implement. Look at every screen in the simulator.
- [ ] **Step 4:** Run the whole suite. Expected: pass.
- [ ] **Step 5:** Commit `feat: add the Apps screen`.

---

## Done when
- `shuffy new`, `pack`, `install`, `update` and `remove` work on the Mac and on Linux, and the Apps screen does the same with the knob in the simulator.
- The whole suite passes on Python 3.11 and 3.14 on the Mac and in the Linux virtual machine.
- One fresh reviewer has read the whole branch and what it found is fixed.
- Not part of this: locking apps in, real devices, publishing. The docs say so.
