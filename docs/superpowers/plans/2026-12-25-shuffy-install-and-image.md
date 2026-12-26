# shuffy one-line installer and SD card image: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Shuffy OS gets onto a Raspberry Pi Zero 2 W with one command or by flashing one card, starts at every boot, locks apps in, and can be removed again.

**Architecture:** `software/install.sh` does all the work. The one-line `install.sh` downloads a release and calls it; the image builder calls it inside the official Raspberry Pi OS image. Everything it changes on the system goes through one small Python file that keeps the originals and can put them back. Apps are started by systemd in a sandbox instead of as ordinary processes.

**Tech Stack:** POSIX sh, Python 3.13 (standard library, Pillow, jeepney), systemd 257, Debian packages, GitHub Actions on ARM.

**Spec:** `docs/superpowers/specs/2026-12-25-shuffy-app-platform-design.md`, sections "The core", "Running an app", "Linux", "Installing", "Testing". This is step 4 of its order of work.

## Decisions of this plan

Approving the plan approves these. 1 and 3 differ from the design.

1. **Trixie only, no Bookworm.** Shuffy OS was tested with the MPD, NetworkManager, BlueZ and BlueALSA of Trixie. On Bookworm the installer stops and says so, before it changes anything.
2. **Everything comes from Debian and Raspberry Pi packages.** `python3-luma.oled` and `python3-jeepney` exist there, so there is no venv and nothing from PyPI. Only apps with `requires` still use pip.
3. **MPD and Bluetooth start when they are needed, and then stay.** Stopping them again saves only memory and costs waiting time. The Bluetooth radio itself is off while no headphones are known, as today.
4. **The old player is no longer installed.** `shuffy.app` and its two sound files stay in the repository until Shuffy OS has run on a real board. The emulator's tests still use them: before they go, tell the emulator chat and the overview chat.
5. **Hidden Wi-Fi networks** can be joined: "Other network" in the Wi-Fi list.
6. **The Wi-Fi country is asked once**, the first time Wi-Fi is used and none is set. A fresh Raspberry Pi OS blocks Wi-Fi until then.
7. **The app list stays empty.** It is served from `catalog/index.json` on `main`, which is online. The Apps screen already says when there is nothing in it.
8. **Nothing is published by this plan.** The release and the image are built and tested. The first release happens when the owner says so; until then the one-line command says that there is no release yet.

## Order

Step 1 of Task 7, looking into the official image, comes before everything else: Tasks 2 and 5 rest on what is in it. Then the tasks in their order. Tasks 5 and 6 need nothing from 3 and 4.

## What is not solved here

- **Music on a card without SSH.** Until the Drop app exists (second part of step 3), music gets on the device only over SSH, or with the card in a Linux computer. The guide says so. The first public image should wait for Drop.
- **The shared folder `/srv/shuffy`** of the design comes with the second part of step 3. Music stays in `/srv/music`.
- **Nothing here proves that a real Pi starts.** The image is checked from the inside and its Linux is started in a container. The kernel, the firmware, the screen and the power need the board.

## Global Constraints

- Raspberry Pi OS Lite, 64-bit, Trixie. Pi Zero 2 W, 512 MB.
- **GPIO24 is never opened.** `config.txt` sets it high, the shutdown hook sets it low. No app may reach GPIO or SPI.
- A reboot cuts the power unless the knob is held: the installer asks for a restart, and never restarts by itself.
- Power can vanish at any moment. Every step leaves the old state or the new one, and running the installer again repairs what was left.
- Python >= 3.11 for the library and the simulator. Dependencies stay Pillow and jeepney.
- No Docker, for anything.
- No default password. SSH stays as it was; in the image it is off.
- Every file of the system that is changed or replaced is kept first, once, and `shuffy uninstall` puts it back.
- Texts for the user: short, plain English, no internal names.
- The simulator and the emulator keep starting apps as ordinary processes. What is only for the device depends on `/etc/shuffy-device`.
- Commit only named files, never `git add -A`. No push.

## Facts this plan relies on

Checked 2026-12-25; "machine" is the Debian 13 test machine.

| Fact | From |
|---|---|
| `systemd-run --wait --pipe` with `DynamicUser` gives a throwaway user, a data folder that stays, passes on output and exit code | tried, machine |
| `PrivateDevices` leaves only harmless devices; `/home` and `/root` cannot be read; `IPAddressDeny=localhost` keeps an app away from MPD's port | tried, machine |
| A folder of `StateDirectory=shuffy-apps/<id>` is in `/var/lib/private`, linked from `/var/lib/shuffy-apps/<id>` | tried, machine |
| Debian 13 has `python3-luma.oled` 3.10.0, `python3-jeepney` 0.9.0, `bluez-alsa-utils` 4.3.1, `systemd-container` 257 | tried, machine |
| The start line of the image contains `resize`; `resize_early` enlarges the partition before Linux starts. No restart in it | source of raspberrypi-sys-mods, pi-gen |
| The image has cloud-init and reads `user-data`, `network-config`, `meta-data` from the boot partition | source of pi-gen |
| Without a country the image has `WirelessEnabled=false`, and Wi-Fi is blocked | source of pi-gen |
| Imager entry needs: `name`, `description`, `icon`, `url`, `extract_size`, `extract_sha256`, `image_download_size`, `release_date`, `devices`; `init_format` may be `cloudinit-rpi`; `.xz` works | schema of rpi-imager |
| GitHub's ARM machines are free for public repositories, 14 GB of disk | GitHub's documentation |

**To check first in the task that needs it:** whether the memory limit works on Raspberry Pi OS or needs `cgroup_enable=memory` (Task 2); which service finishes the enlarging and whether it restarts (Task 7, in the image itself); the tag of the Zero 2 W in Imager's list, expected `pi3-64bit` (Task 7).

## Review Focus

1. The installer is interrupted by a power cut at any line, and run again: it must finish, and the originals must still be the originals. (Task 1, 2)
2. The user has changed `/etc/mpd.conf`, `/etc/asound.conf` or `config.txt` after the installation: neither update nor uninstall may silently lose that. (Task 1)
3. An app starts children, ignores the request to end, fills the memory or its data folder, or connects to the socket from another process. (Task 3)
4. The download is a web page instead of a release, is cut short, or there is no network. (Task 6)
5. A card is flashed without any settings: no user exists, no network, no country. shuffy must start all the same. (Task 5, 7)

## Where things are on the device

```
/opt/shuffy/versions/<version>-<n>/    shuffy/ apps/ etc/ VERSION, complete before it is used
/opt/shuffy/current                    link to the one in use, switched in one move; the one before stays
/usr/local/bin/shuffy                  the command
/etc/shuffy-device                     says "this is a real shuffy"
/var/lib/shuffy/                       installed apps, settings (as today)
/var/lib/shuffy-apps/<id>              what apps saved
/var/lib/shuffy-setup/                 record.json and the kept originals
/run/shuffy/app.sock, command.sock
```

## Files

```
install.sh                              one-line installer (Task 6)
software/install.sh                     does the installing (Task 2)
software/shuffy/system_setup.py         keeps, replaces and puts back files, units, lines (Task 1)
software/shuffy/bootconfig.py           + cmdline.txt (Task 2)
software/shuffy/core/sandbox.py         SandboxRunner (Task 3)
software/shuffy/device_commands.py      push, uninstall, update --system (Task 4)
software/etc/systemd/...                shuffy.service, bluealsa and journal settings (Task 2)
image/build.sh, image/base.txt, image/manifest.py      (Task 7)
tools/make_release.py                   shuffy.tar.gz and SHA256SUMS (Task 6)
.github/workflows/release.yml           (Task 7)
software/tests/device/                  run as root on a throwaway Linux only (Task 2, 3, 7)
docs/install.md                         (Task 8)
```

---

### Task 1: Change the system so that it can be put back

**Files:** Create `software/shuffy/system_setup.py`. Test `software/tests/platform/test_system_setup.py`.

**Interfaces:**
- Produces `class SystemSetup(root: Path = Path("/"), run=subprocess.run)`; every path below is given as on the device and applied under `root`:
  - `put(source: Path, to: str, mode: int = 0o644) -> bool`: True if it changed something. Before the first change the original is kept, or it is noted that there was none.
  - `edit(path: str, change: Callable[[str], str]) -> bool`: the same for a text file that shuffy only adds to.
  - `enable(unit: str)`, `disable(unit: str)`, `mask(unit: str)`: note the state before, once.
  - `restore() -> list[str]`: undoes everything in reverse order. Returns the files it did not touch because the user had changed them; ours is then kept next to it as `<name>.shuffy`.
- Command line: `python3 -m shuffy.system_setup restore`.
- `record.json`: `{"version": 1, "files": {path: {"kept": name | null, "ours": sha256, "mode": int}}, "edits": {...}, "units": {unit: "enabled" | "disabled" | "masked" | "missing"}}`. Written with a temporary file, `fsync` and `os.replace`, **before** the change it describes.

**Rules:**
- An edited file (`config.txt`, `cmdline.txt`) is restored by taking out our part, not by copying the old file back: the user may have changed other lines since.
- `put` on a file the user has changed since our last `put`: the user's file is kept as `<name>.before-shuffy-update`, ours is written, and one line says so.
- Installations of the old player left `*.shuffy-orig` files. If one exists, it is the original.

- [x] **Step 1: Write the failing tests**

```python
def test_put_keeps_the_original_once(setup):            # put twice with different content; restore gives the first content back
def test_put_the_same_again_changes_nothing(setup):     # returns False, file's mtime unchanged
def test_new_file_is_gone_after_restore(setup):
def test_mode_and_link_are_restored(setup):             # original was a link, original was 0600
def test_changed_by_the_user_is_not_lost(setup):        # by put: *.before-shuffy-update; by restore: file stays, name is returned
def test_edit_is_taken_out_and_other_lines_stay(setup):
def test_units_get_their_old_state(setup):              # was enabled -> disable -> restore enables; was masked stays masked
def test_power_cut_at_every_step(setup, cut):           # `cut` raises at the n-th file operation, for every n; then run again to the end and restore: root is as before
def test_original_of_the_old_player_is_used(setup):     # /etc/mpd.conf.shuffy-orig exists
def test_restore_twice_and_without_record(setup):       # says nothing to do, no error
```

- [x] **Step 2:** `cd software && .venv/bin/python -m pytest -q tests/platform/test_system_setup.py`. Expected: fail, no module `system_setup`.
- [x] **Step 3:** Implement with the standard library only: it runs before any package is installed.
- [x] **Step 4:** Run the whole suite. Expected: pass.
- [x] **Step 5:** Commit: `Change system files so that they can be put back`.

### Task 2: The installer installs Shuffy OS

**Files:** Rewrite `software/install.sh`. Change `software/shuffy/bootconfig.py`, `software/etc/systemd/system/shuffy.service`, `software/shuffy/__init__.py`, `software/shuffy/services/system.py`, `software/tests/test_install.py`, `software/tests/test_bootconfig.py`. Create `software/etc/bluealsa.conf`, `software/etc/systemd/system/shuffy-first-start.service`, `software/tests/device/conftest.py`, `software/tests/device/test_install.py`.

**Interfaces:**
- Consumes: `SystemSetup`.
- Produces:
  - `sudo sh software/install.sh`, with `SHUFFY_IMAGE=1` when it runs inside an image: nothing is started, no user is looked for.
  - `bootconfig.apply_cmdline(text: str) -> str` and `bootconfig.remove(text: str) -> str`.
  - `shuffy.version() -> str`: from the file `VERSION`, else from the package's data. "About" uses it.
  - Group `shuffy`; the user who ran sudo is in it.

**The order in `install.sh`:**
1. Refuse, before changing anything: not root; not 64-bit ARM; not Trixie; less than 1 GB free. If the model is not a Zero 2 W, warn and go on.
2. `dpkg --configure -a`, for an installation that was cut off. Then packages with `--no-install-recommends`: `python3-pil python3-luma.oled python3-jeepney python3-spidev python3-lgpio python3-evdev python3-pip mpd alsa-utils bluez bluez-alsa-utils raspi-utils network-manager`.
3. Copy to `/opt/shuffy/versions/<version>-<n>`, `sync`, switch the link `current`, remove all but the newest two and what the old player left (`/opt/shuffy/shuffy`, `/opt/shuffy/venv`).
4. Through `SystemSetup`: `config.txt`, `cmdline.txt`, `mpd-os.conf` as `/etc/mpd.conf`, `asound-os.conf` as `/etc/asound.conf`, watchdog, shutdown hook, `shuffy.service`, `bluealsa` only for `hci0` with `a2dp-source`, the `shuffy` command, `/etc/shuffy-device`.
5. Units off: `mpd.service`, `mpd.socket` (masked: it would open port 6600 to the network), `apt-daily.timer`, `apt-daily-upgrade.timer`, `man-db.timer`, `NetworkManager-wait-online.service`, `serial-getty@ttyS0.service`, `serial-getty@ttyAMA0.service`, `ModemManager.service`, `rpi-connect-lite` units if they are there and nobody uses them. On: `shuffy.service`.
6. `/srv/music` as today; without a user it belongs to root.
7. "Done. Switch off and on to start shuffy", and how to remove it.

**`shuffy.service`:** `ExecStart=/usr/bin/python3 -m shuffy.core`, `Environment=PYTHONPATH=/opt/shuffy/current`, `RuntimeDirectory=shuffy`, `OOMScoreAdjust=-900`; `After=` and `Wants=mpd.service` go. The rest stays: `Type=notify`, `WatchdogSec=20`, `Restart=on-failure`, `StartLimitIntervalSec=0`, `KillMode=mixed`.

**cloud-init** stays for the first start, because Imager's settings come through it. After the first start that finished (`cloud-init status` says done), shuffy writes `/etc/cloud/cloud-init.disabled`. `shuffy-first-start.service` does that, not the core.

**Tests on Linux:** `tests/device` runs only as root and only if `SHUFFY_THROWAWAY=1`, otherwise it skips. The machine script sets it. `~/.cache/shuffy-vm/tool/real.sh` gets a third disk for it, without the test packages.

- [x] **Step 1: Write the failing tests**

```python
# tests/test_bootconfig.py
def test_cmdline_stays_one_line_and_keeps_every_word():     # also "resize", root=PARTUUID=..., words added by Imager
def test_cmdline_twice_is_the_same():
def test_remove_gives_the_original_back():                  # config.txt and cmdline.txt, also with user lines added later
# tests/test_install.py: today's checks of latch, config.txt and sound card, on the new files
# tests/device/test_install.py
def test_install_twice():               # second run: exit 0, no file changed, one version folder
def test_service_and_units():           # systemd-analyze verify is silent; states as listed above
def test_shuffy_starts_and_answers():   # systemctl start shuffy; `shuffy status` within 10 s, with pretend pins from the emulator's bus or without a screen
def test_port_6600_is_not_open_to_the_network():
def test_cut_off_and_run_again():       # kill install.sh after 1, 3, 8 s; run again: complete
def test_uninstall_leaves_nothing():    # list of files and units in /etc, /usr/local, /opt, /boot before and after are the same, except packages and /srv/music
def test_wrong_system_changes_nothing():    # /etc/os-release says bookworm: exit 1, one plain line
```

- [x] **Step 2:** Run them on the Mac and on the machine. Expected: fail.
- [x] **Step 3:** Check whether the memory limit is there on Raspberry Pi OS (`/sys/fs/cgroup/cgroup.controllers` contains `memory` with its own start line). If it is not, `apply_cmdline` adds `cgroup_enable=memory`; if it is, `cmdline.txt` is left alone and `apply_cmdline` is not written.
- [x] **Step 4:** Implement. **Step 5:** All pass, Mac and machine. **Step 6:** Commit: `Install Shuffy OS instead of the old player`.

### Task 3: Apps run locked in

**Files:** Create `software/shuffy/core/sandbox.py`, `software/tests/device/test_sandbox.py`. Change `software/shuffy/core/__main__.py`, `software/shuffy/core/runner.py`, `software/shuffy/commands.py`, `software/shuffy/installer.py`. Test also `software/tests/platform/test_sandbox.py`.

**Interfaces:**
- Consumes: the methods of `ProcessRunner`: `start(manifest, socket_path)`, `running()`, `exit_code()`, `owns(pid)`, `kill()`, `log()`, `on_exit`.
- Produces: `class SandboxRunner(ProcessRunner)`; `properties(manifest: Manifest) -> list[str]`, the systemd settings of one app, without starting anything.
- `commands.DATA` is `/var/lib/shuffy-apps` on the device. `Installer.saved`, `remove` and `forget` follow the link into `/var/lib/private`.

**Rules:** The unit is always `shuffy-app.service`, started with `systemd-run --wait --pipe --collect`. `owns(pid)`: the line of `/proc/<pid>/cgroup` is `/system.slice/shuffy-app.service`. `kill()`: `systemctl kill --signal=KILL`, then wait until the unit is gone, at most 1 s; a leftover from a crashed core is ended the same way at the start.

| Always | |
|---|---|
| User | `DynamicUser=yes`, `StateDirectory=shuffy-apps/<id>`, `NoNewPrivileges=yes`, `CapabilityBoundingSet=` |
| Files | `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`, `InaccessiblePaths=/run/dbus /srv/music /boot/firmware -/var/lib/shuffy-setup` |
| Devices | `PrivateDevices=yes`; no GPIO, SPI, I2C, input |
| Kernel | `ProtectKernelTunables`, `ProtectKernelModules`, `ProtectControlGroups`, `ProtectProc=invisible`, `RestrictNamespaces`, `SystemCallFilter=@system-service` |
| Limits | `MemoryMax=350M`, `MemorySwapMax=0`, `TasksMax=128`, `OOMScoreAdjust=500` |

| Permission | Changes |
|---|---|
| none of these | `PrivateNetwork=yes` |
| `network` | no `PrivateNetwork`; `IPAddressDeny=localhost`, so that MPD needs `music` |
| `sound` | `/dev/snd` with the group `audio`; the sounds themselves come with the second part of step 3 |
| `files` | `/srv/music` readable; `files-write` also writable |
| `music`, `wifi` | nothing here: the core checks them at each request, as today |

The app's socket moves to `/run/shuffy/app.sock`, mode 0666: who may talk is decided by `owns`, as today. `commands.install` no longer says "Apps are not locked in yet" on the device; in the simulator it still does.

- [x] **Step 1: Write the failing tests**

```python
# tests/platform/test_sandbox.py, on any computer
def test_properties_of_each_permission():       # the two tables, one case per line
def test_no_permission_opens_gpio_or_spi():     # every combination of permissions
# tests/device/test_sandbox.py, a hostile app that reports what worked
def test_a_normal_app_draws_saves_and_ends():       # Breakout: first picture, high score still there after a second start
def test_what_an_app_cannot_reach(path):            # /dev/gpiochip0, /dev/spidev0.0, /dev/input/event0, /run/shuffy/command.sock, /run/dbus, /root, another app's data, /etc/NetworkManager/system-connections
def test_network_only_with_permission():            # without: no address but its own; with: a server on the machine's other address answers, 127.0.0.1:6600 does not
def test_too_much_memory_ends_the_app_not_shuffy(): # "stopped", core has the same pid
def test_children_and_deaf_ones_are_gone_after_home():
def test_another_process_is_refused_at_the_socket():
def test_core_crashes_and_the_app_is_gone():        # kill -9 of the core; after the restart: home, no shuffy-app.service
def test_remove_with_and_without_its_data():
def test_start_time():                              # printed: from start to the first picture. Not a limit here
```

- [x] **Step 2:** Run. Expected: fail. **Step 3:** Implement. **Step 4:** All pass; the whole suite too, in the simulator nothing changes. **Step 5:** Commit: `Lock apps in on the device`.

### Task 4: `push`, `uninstall`, `update --system`, and the owner's rights

**Files:** Create `software/shuffy/device_commands.py`, `software/tests/platform/test_device_commands.py`. Change `software/shuffy/cli.py`, `software/shuffy/core/command.py`, `software/shuffy/services/system.py`.

**Interfaces:**
- Produces:
  - `push(folder: Path, to: str, run=subprocess.run) -> int`. `shuffy push ./breakout [someone@]shuffy.local`: packs, checks the manifest first, copies with `scp`, then `ssh -t ... sudo shuffy install <file>` and `shuffy run <id>`. Nothing of the app's name reaches a remote shell unquoted.
  - `uninstall(yes: bool, delete_data: bool | None) -> int`: only on the device, asks, stops shuffy, `SystemSetup.restore()`, removes `/opt/shuffy` and the command last. Installed apps and what they saved stay unless told otherwise. Music and packages always stay, and it says so.
  - `update --system`: `apt-get update`, `apt-get -y full-upgrade`, then says that shuffy has to be switched off and on. Refuses together with an app's name.
- The command socket becomes mode 0660, group `shuffy`: `run`, `logs`, `status` work without sudo. `install`, `remove`, `update`, `uninstall` without root say `Run it with sudo` and change nothing.
- `check_update` in Settings: asks GitHub for the newest release, at most 10 s: "This is the newest", or "0.3.0 is out. Over SSH: sudo shuffy update --shuffy". `update --shuffy` downloads and runs the one-line installer of Task 6; until that exists it is tested with a recorder. Without a network: "No answer".

- [x] **Step 1: Write the failing tests** (`run` is a recorder; `ssh` and `scp` are small scripts in a folder at the front of `PATH`)

```python
def test_push_order_and_quoting():          # folder and user with spaces, quotes, a leading dash: refused or quoted
def test_push_stops_at_the_first_failure(): # broken manifest: nothing is copied; scp fails: nothing is installed
def test_uninstall_asks_and_no_changes_nothing():
def test_uninstall_on_a_computer_is_refused():
def test_update_system_only_on_the_device():
def test_without_root_says_sudo(command):
def test_socket_belongs_to_the_group():
def test_check_update(answer):              # newer, same, older, no release (404), rubbish, silence
```

- [x] **Step 2:** Run. Expected: fail. **Step 3:** Implement. **Step 4:** Whole suite, Mac and machine: pass. **Step 5:** Commit: `Add push, uninstall and system updates`.

### Task 5: Wi-Fi on a fresh card: country and hidden networks

The screens belong to the controls chat: agree on the texts with it before Step 3.

**Files:** Change `software/shuffy/services/wifi.py`, `software/shuffy/sim/pretend.py`, `software/apps/settings/main.py` and its Wi-Fi file, `docs/apps/README.md`. Test `software/tests/platform/test_wifi_service.py`, `test_settings_app.py`, `software/tests/real/test_wifi.py`.

**Interfaces:**
- `wifi.state()` gets `"country": str | None`.
- New calls, only for shuffy's own apps: `countries -> [{"id": "DE", "name": "Germany"}]` from `/usr/share/zoneinfo/iso3166.tab`, sorted by name; `set_country(id)`, which runs `raspi-config nonint do_wifi_country <id>` and accepts only ids of that list.
- `join(name, password=None, hidden=False)`: a hidden one is asked for by name, and its profile keeps `802-11-wireless.hidden`.

**Rules:** The country is asked before the first search if there is none, once. Pressing back leaves Wi-Fi off. Without `raspi-config` (test machine) the country counts as set. A hidden network that does not answer within the time of `join` says "No answer", and its profile is removed.

- [x] **Step 1: Write the failing tests**

```python
def test_country_is_asked_once(both):               # none -> countries -> set -> search works; next time not asked
def test_a_country_that_does_not_exist(both):       # "XX", "DE; reboot": refused, nothing is run
def test_wifi_is_switched_on_after_the_country(real):
def test_join_a_hidden_network(both):               # open and with a password
def test_hidden_network_that_is_not_there(both):    # "No answer", known networks unchanged
def test_other_network_in_settings():               # name, then password, both typed with the keyboard screen
# tests/real: hostapd with ignore_broadcast_ssid=1
def test_real_hidden_network():
```

- [x] **Step 2:** Run. Expected: fail. **Step 3:** Implement. **Step 4:** All pass, also `tests/real/test_wifi.py`. **Step 5:** Commit: `Ask for the Wi-Fi country and join hidden networks`.

### Task 6: The one-line installer and the release

**Files:** Create `install.sh`, `tools/make_release.py`, `software/tests/test_one_line.py`.

**Interfaces:**
- `curl -fsSL https://raw.githubusercontent.com/CJBrandi/shuffy/main/install.sh | sudo sh`
- `tools/make_release.py <version> <folder>` writes `shuffy.tar.gz` (`software/` without tests, `catalog/`, `LICENSE`, `THIRD_PARTY.md`, `VERSION`) and `SHA256SUMS`. The same commit gives the same bytes.
- Variables for tests and for older versions: `SHUFFY_VERSION`, `SHUFFY_FROM` (address or folder).

**Rules:** The whole script is one function that is called in the last line, so that half a script does nothing. It checks the system first, downloads to a fresh folder that is removed in every case, checks the sum, checks that every path in the archive stays inside, unpacks, and calls `software/install.sh`. The guide says what the sum protects from: a broken download, not a stolen GitHub account.

- [x] **Step 1: Write the failing tests** (with a small web server on localhost)

```python
def test_every_cut_of_the_script_does_nothing():    # first n bytes, for 50 values of n: no download, no change
def test_good_release_runs_the_installer():         # with a recorder in place of software/install.sh
def test_bad_download(kind):                        # sum wrong, cut short, web page, 404 "There is no release yet", no network
def test_paths_that_leave_the_folder_are_refused():
def test_release_is_the_same_twice():
def test_release_has_what_the_device_needs_and_no_private_files():
```

- [x] **Step 2:** Run. Expected: fail. **Step 3:** Implement. **Step 4:** Pass; on the machine once for real, from a local folder. **Step 5:** Commit: `Add the one-line installer`.

### Task 7: The SD card image

Needs the owner's yes to download the official image (about 530 MB, raspberrypi.com) and the Debian package `systemd-container` for tests.

**Files:** Create `image/build.sh`, `image/base.txt` (address and SHA-256 of the official image), `image/manifest.py`, `.github/workflows/release.yml`, `software/tests/device/test_image.py`, `software/tests/test_image_manifest.py`.

**Interfaces:**
- `sudo image/build.sh <official.img.xz> <shuffy.tar.gz> <folder>` on ARM Linux writes `shuffy-<version>.img.xz` and `shuffy.json`, the list for Imager. It checks the sum of the official image first.
- `manifest.py`: `entry(version, date, url, image: Path, unpacked: Path) -> dict`, with `init_format: "cloudinit-rpi"` and `devices: ["pi3-64bit"]`.

**Steps of `build.sh`:** unpack; enlarge file and partition 2 by 1.5 GB; mount; `chroot` with `SHUFFY_IMAGE=1 sh install.sh`; delete package lists, caches, logs, `machine-id` and SSH keys; shrink the file system and the file; compress. A trap unmounts everything, also after an error.

**`release.yml`:** starts with a tag `v*` or by hand, on `ubuntu-24.04-arm`. By hand it only builds and tests. With a tag it also makes a **draft** release: the owner publishes it. On other branches than `main` it uses `continue-on-error`, so that a try sends no e-mail.

- [x] **Step 1: Look first.** Mount the official image and write down in this plan: what finishes the enlarging and whether anything restarts; the start line; which units are on; how a card without a user behaves (`userconfig.service`); whether the packages of Task 2 are there. Change Tasks 2 and 5 if they are wrong about it.
**Found in the image of 2026-12-24 (3.1 GB, 301 MB free):**
- The enlarging happens in the initramfs, without a restart. The word `resize` in `cmdline.txt` starts it, and the disk id is corrected there as well. A restart comes only with Imager's old `firstrun.sh` format, or if somebody turns on SPI, I2C or serial in Imager.
- The device tree of the Zero 2 W switches the memory limit off; the Pi's kernel accepts `cgroup_enable=memory` in `cmdline.txt`.
- The user `pi` exists and is locked. Imager's user is made by cloud-init at the first start, long after shuffy was installed, so `shuffy-first-start.service` gives that user its rights.
- Without a user, `userconfig.service` asks on a monitor for ever and holds debconf's lock. Our drop-in lets it run only if the answer is on the card.
- Debian runs `cloud-final.service` after `multi-user.target`. A service that waits for it must be wanted by it, not by the target.
- `machine-id` contains `uninitialized`, and `/etc/resolv.conf` is `nameserver 8.8.8.8`.

- [x] **Step 2: Write the failing tests**

```python
def test_manifest_has_every_field():    # the nine required ones, sizes in bytes, sums of the right files
def test_partitions_and_start_line():   # still two, root= matches, "resize" is there, config.txt has GPIO24 high
def test_no_secrets_and_no_identity():  # no ssh_host_*, machine-id empty, no user with a password, ssh off, no private file of this computer
def test_its_linux_starts(settings):    # systemd-nspawn --boot, without settings and with a user-data as Imager writes it: shuffy.service is running or waiting for its pins, no unit failed that did not fail in the official image
def test_no_restart_at_the_first_start():
def test_built_twice_from_the_same_input():     # same list of files and contents
```

- [x] **Step 3:** Run. Expected: fail. **Step 4:** Implement; build on the machine. **Step 5:** All pass. Print the size of the image, and memory and number of processes of its idle Linux next to the official one's. **Step 6:** Commit: `Build the SD card image`.

### Task 8: Guide, checklist, and everything together

**Files:** Create `docs/install.md`. Change `README.md`, `software/README.md`, `docs/hardware-test.md`, `docs/apps/README.md`, `docs/superpowers/plans/2026-12-25-shuffy-real-services-interfaces.md`.

- [x] **Step 1:** `docs/install.md`: the card with Imager; the card with any other program; one command; where music goes; updating; removing. Each with what is seen on the screen. It says at the top that nobody has done it on a real board yet.
- [x] **Step 2:** `docs/hardware-test.md`, before the sound: first start (does it restart by itself, and does it stay on?), time to the menu (target 25 s), idle load (target below 1 % of one core), memory (target below 60 MB), an app that crashes, power off, power cut while installing an app, uninstall.
- [x] **Step 3:** `test_docs.py`: every command in `docs/install.md` exists, and every link leads somewhere.
- [x] **Step 4:** All tests: Mac 3.11 and 3.14, machine, `tests/real`, `tests/device`. Ask the emulator chat to run its own.
- [x] **Step 5:** One review of the whole branch by a fresh reviewer, with the Review Focus above. Fix what is critical or important, each with a test that failed first.
- [x] **Step 6:** Commit, and hand it to the overview chat for `main`. **No tag, no release.**
