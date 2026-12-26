# shuffy real services: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

Status: **built.** Tested with pretend programs, and with the real MPD, ALSA, NetworkManager, BlueZ and BlueALSA of Debian 13 on pretend radios and a pretend sound card (`software/tests/real`). Nothing has run on a real shuffy: `docs/hardware-test.md` is what to check there.

**Goal:** Music and Settings do on a real shuffy what they do in the simulator: play songs, change the volume, join Wi-Fi, use Bluetooth headphones, rename the device.

**Architecture:** Five services take the place of the pretend ones, with the same calls and the same states, so no screen changes. Each one talks to a part of Linux that exists already: MPD, ALSA, NetworkManager, BlueZ, systemd. A missing or crashed part gives a clear sentence, never a dead shuffy.

**Tech stack:** Python 3.11+. One new dependency, `python3-jeepney` (pure Python, speaks D-Bus, Linux's message system). New on the device: `bluez-alsa-utils`. Both are in Debian Bookworm and Trixie.

**Spec:** `docs/superpowers/specs/2026-12-25-shuffy-app-platform-design.md`, sections "Library", "Sound", "Linux"; step 3 of its order of work. `docs/superpowers/specs/2026-12-25-shuffy-controls-and-screens-design.md`, step 3 of its order of work. Calls and states: `software/shuffy/sim/pretend.py` and `docs/apps/protocol.md`.

**This is the first of two parts.** The second gets its own plan: sounds of apps, shared files and `pick_file`, Nearby, Drop. Bluetooth stays for sound devices only (owner, 2026-12-25): none for apps, no keyboards or gamepads.

## Decided here, for the owner to correct
1. **Volume limit for Bluetooth:** the same as on the jack, 9 dB below full, as a named constant of its own. It starts at 20 % after every start of shuffy. The same headphones coming back keep their value; different ones start at 20 %, or lower if it was lower, so a loud setting for quiet headphones never reaches louder ones. Headphones have an amplifier and volume buttons of their own, so shuffy cannot promise a safe loudness there. The docs say so and do not call it protection.
2. **Over Bluetooth only one program plays at a time.** While music plays there, sounds of other apps are not heard. If another app has the headphones when music should start, `play` fails with `Another app is using the headphones`. Mixing them needs a full sound server, which costs memory and computing time all the time.
3. **MPD starts when music is first needed and then stays.** The design said it also stops again. When paused it only waits, and starting it again would make the first click slow.
4. **Playlists** are `.m3u` files in `/srv/music/playlists`, with paths relative to `/srv/music`. Entries whose file is missing are left out, and the name is shown without `.m3u`.
5. **Today's player keeps working.** The new sound settings are separate files. Step 4 installs them together with the switch to Shuffy OS, because the old player would have no volume control with them.
6. **No system updates from the screen.** "Check for update" says how to do it until step 4.

## Global constraints
- Python 3.11 is the oldest version. No Docker. No code may open GPIO24.
- **Never louder than the limit, at no moment.** ALSA creates a volume control at its maximum. So: create it by playing one silent sample, set the start value, read it back, and only then let MPD play. If any of this fails, there is no sound and a message.
- A Wi-Fi password is never printed, logged, put into an error text or into the arguments of a program.
- `state()` never waits. While MPD, NetworkManager or BlueZ is not there, it raises `ServiceError` with a short text (5 lines of 21 letters at most), and `changed()` is called once it works again. The screens then show "unavailable" (controls-ui 8210371).
- Slow calls run in the service's own thread, as today.
- Exact texts the screens rely on: `Wrong password`, `No answer`, `Wi-Fi is off`, `It needs a password`, `shuffy cannot join this kind of network`, `That song is gone`, `That playlist is gone`, `This playlist is empty`, `No music yet\nCopy songs to the music folder.`
- `shuffy.app`, `install.sh`, `shuffy.service`, `etc/asound.conf` and `etc/mpd.conf.shuffy` stay unchanged.
- Nothing is called working on hardware before it ran on a real Pi.
- Branch `app-platform`, one commit per task, only named files, never `git add -A`. No push: the chat "Software and emulation changes overview" merges and pushes.

## Review focus
1. Loud sound: at the first start, after a crash of MPD, when switching between jack and Bluetooth. (Tasks 2, 3, 5)
2. Headphones run out of battery or go out of range while a song plays: it pauses, and does not go on out loud from another output. (Task 5)
3. MPD, NetworkManager or BlueZ is missing, slow or restarts: a sentence on the screen, and it works again afterwards. (Tasks 1, 3, 4, 5)
4. A Wi-Fi password with quotes, spaces and other scripts; a network with a strange or hidden name. (Task 4)
5. 10,000 songs, broken tags, files without a length. (Task 3)

## Testing
| Where | What |
|---|---|
| Mac and Linux, every run | Each service against a pretend MPD and a pretend D-Bus; the same behaviour tests run against pretend and real services |
| Linux virtual machine, a second disk | Real MPD, ALSA, NetworkManager, BlueZ and BlueALSA with radios and a sound card made by the kernel (`mac80211_hwsim`, `hci_vhci`, `snd-aloop`) |
| Emulator | Whole Shuffy OS, as far as the emulator chat imitates these parts |
| Real Pi, by the owner | Checklist in `docs/hardware-test.md`: sound, loudness, range, both radios at once |

The second disk needs downloads from Debian: another kernel, MPD, NetworkManager, BlueZ, BlueALSA and small test tools. That is a few hundred MB (an estimate). First step of Task 2: check that this kernel really has the three modules. If not, that row shrinks to what works, and the report says so.

## Files
```
software/shuffy/bus.py                 the only file that knows D-Bus (Task 1)
software/shuffy/services/__init__.py   real_services(...), used by core/__main__.py (Task 6)
software/shuffy/services/volume.py     (Task 2)
software/shuffy/services/music.py      (Task 3)
software/shuffy/services/library.py    songs, artists, letters; shared with sim/pretend.py (Task 3)
software/shuffy/services/wifi.py       (Task 4)
software/shuffy/services/bluetooth.py  (Task 5)
software/shuffy/services/system.py     (Task 6)
software/shuffy/mpd.py                 more commands, changes reported by MPD (Task 3)
software/etc/asound-os.conf            both outputs with volume and limit (Task 2)
software/etc/mpd-os.conf               both outputs, no volume of its own (Task 3)
software/tests/platform/fakes.py       pretend D-Bus and MPD for tests
docs/hardware-test.md                  checklist for the first real Pi (Task 6)
```

---

### Task 1: D-Bus in one file
**Interfaces, produces:** `bus.py`
- `class BusError(Exception)` with `name: str` (`"timeout"` and `"gone"` for our own).
- `class Bus`: `call(service, path, interface, method, signature="", args=(), timeout=10.0) -> tuple`, `get(service, path, interface, name)`, `set(service, path, interface, name, signature, value)`, `objects(service) -> dict[str, dict[str, dict]]`, `listen(service, callback)` with `callback(path, interface, member, args)`, `provide(path, interface, handler)`, `close()`. Values are plain Python, without D-Bus variants.
- One connection and one reading thread. After the system bus restarted, it connects again and `listen` goes on.

- [ ] **Step 1:** Write the failing tests against a small real D-Bus server of the test (`dbus-daemon`, on Linux) and against a scripted connection (everywhere).
```python
def test_call_gives_plain_values()          # a{sv} -> dict without variants
def test_error_has_its_name()               # BusError.name == "org.freedesktop.DBus.Error.ServiceUnknown"
def test_no_answer_ends_in_time()           # timeout=0.2 -> BusError "timeout" within 0.5 s
def test_calls_from_several_threads()       # 200 calls from 4 threads, every answer at the right caller
def test_listen_and_a_callback_that_fails() # the next signal still arrives
def test_bus_goes_away_and_comes_back()     # "gone" at once, later calls work, listen goes on
def test_only_this_file_imports_jeepney()
```
- [ ] **Step 2:** Run them: they fail, there is no `shuffy.bus`.
- [ ] **Step 3:** Implement. **Step 4:** Whole suite, Mac and Linux: all pass.
- [ ] **Step 5:** Commit `feat: talk to Linux services over D-Bus`. Tell the emulator chat.

### Task 2: Volume
**Interfaces, produces:** `VolumeService(run=subprocess.run)`, `name = "volume"`, call `change {steps}`, state `{percent, output}`; `prepare(output) -> None` (creates the control, sets it, reads it back; `ServiceError("No sound: the volume cannot be set")`); `use(output, device=None)`, where `device` tells headphones apart. ALSA devices `shuffy` and `shuffy_bluetooth`; controls `Shuffy Playback Volume` and `Shuffy Bluetooth Playback Volume`, 0 to 255, -60 to -9 dB, 0 is silence.
- Curve: the one MPD uses today. `a(p) = (e^(0.75p/25) - 1) / (e^4 - 1)`, in dB; -9.0 dB at 100 %, -31.3 at 30 %, at the bottom not below step 1 unless 0 %.

- [ ] **Step 1:** Prepare the second Linux disk; check the three kernel modules.
- [ ] **Step 2:** Write the failing tests.
```python
def test_curve()                            # 0 -> 0; 2 -> at least 1; 30 -> -31.3 dB +-0.2; 100 -> 255; never falling
def test_silent_sample_before_volume_before_music()     # order of the commands
def test_failed_or_wrong_read_back_means_no_sound()
def test_outputs_keep_their_own_percent()   # 30 / 20, as in the pretend service
def test_same_headphones_keep_their_percent()           # 60, gone, back -> 60
def test_other_headphones_are_never_louder()            # was 60 -> 20; was 10 -> 10
def test_real_alsa_is_never_above_the_limit()           # Linux: record from snd-aloop: 100 % is -9.0 dB +-0.3, 0 % is zero
def test_two_programs_at_once_stay_below_the_limit()    # Linux, on the jack
```
- [ ] **Step 3:** They fail. **Step 4:** Implement. **Step 5:** All pass, Mac and both Linux disks.
- [ ] **Step 6:** Commit `feat: one volume with a limit for all sound`.

### Task 3: Music
**Interfaces**
- Consumes: `VolumeService.prepare`.
- Produces, `library.py`: `Song`, `Library(songs, playlists)` with `list(what, id, first)`, `letters(what)`, `songs_of(what, id)`; moved out of `sim/pretend.py`, which uses it from now on.
- Produces, `mpd.py`: `library()`, `playlists()`, `load(files, at)`, `play()`, `pause()`, `next()`, `previous()`, `status()`, `wait_for_change()` on a second connection, `output(name)`.
- Produces, `music.py`: `MusicService(volume, start=...)`, same calls and state as `PretendMusic`. `start` runs `systemctl start mpd`.
- shuffy mixes the order itself, `random` stays 0, so `previous` goes back to the song that was really played.

- [ ] **Step 1:** Turn the music tests of the pretend service into tests for both: every one runs with `PretendMusic` and with `MusicService` on the pretend MPD. Add:
```python
def test_volume_is_ready_before_the_first_play()
def test_mpd_dies_while_playing()           # sentence, then the next play works
def test_mpd_comes_back_with_an_empty_queue()           # loaded is False
def test_song_removed_while_the_list_is_open()          # "That song is gone"
def test_10000_songs_in_time()              # list and letters from memory under 50 ms on the Mac
def test_odd_names()                        # quotes, backslash, line break in a tag, other scripts
def test_playlist_with_missing_files()
def test_headphones_used_by_another_app()   # play fails with the sentence, playing is False
def test_real_mpd()                         # Linux: play, next, pause, playlist, new file is found
```
- [ ] **Step 2:** They fail. **Step 3:** Implement. **Step 4:** All pass everywhere.
- [ ] **Step 5:** Commit `feat: real music through MPD`.

### Task 4: Wi-Fi
**Interfaces, produces:** `WifiService(bus)`, same calls and state as `PretendWifi`; `scan` at most 30, strongest first, one line per name.
- Join waits at most 30 s. The state reason of the device decides between `Wrong password` and `No answer`. A new network that failed is not kept; a known one is not lost by a wrong password typed later.
- WPA2 and WPA3 with a password and open networks. Networks with a user name, and WEP: not supported.

- [ ] **Step 1:** Behaviour tests for both services, plus:
```python
def test_password_is_nowhere_else()         # log, errors, arguments of programs
def test_password_with_everything()         # quotes, spaces, 63 characters, other scripts refused before sending
def test_same_name_twice_and_hidden_ones()
def test_wrong_password_for_a_known_network_keeps_the_old_one()
def test_networkmanager_missing_or_restarting()
def test_real_wifi()                        # Linux: hostapd on a second pretend radio: right, wrong, open, forget, off and on
```
- [ ] **Step 2 to 4:** Fail, implement, pass everywhere. **Step 5:** Commit `feat: real Wi-Fi`.

### Task 5: Bluetooth headphones
**Interfaces, consumes:** `VolumeService`, `MusicService.output(name)`. **Produces:** `BluetoothService(bus, volume, music)`, same calls and state as `PretendBluetooth`; `search` lists only devices that can play sound.
- Connecting: pair, trust, connect, wait for BlueALSA's sound connection (15 s, otherwise `No answer`), prepare the volume, then switch MPD's output.
- **Connection lost: pause first, then switch to the jack.** The same when the user disconnects them.
- The radio is off until headphones are searched for or known ones exist. Known headphones that connect by themselves are used.

- [ ] **Step 1:** Behaviour tests for both services, plus:
```python
def test_lost_headphones_pause_the_music()  # pause is sent before the output changes; then playing False, output "wired"
def test_volume_is_ready_before_the_switch()
def test_headphones_connect_by_themselves()
def test_connected_but_no_sound_connection()            # "No answer", and disconnected again
def test_bluez_or_bluealsa_missing()
def test_real_bluez()                       # Linux: search, pair, connect and forget with a pretend headset
```
- [ ] **Step 2 to 4:** Fail, implement, pass everywhere. **Step 5:** Commit `feat: real Bluetooth headphones`.

### Task 6: Device, wiring, documents
**Interfaces, produces:** `SystemService(settings, apps, bus)`, same calls and state as `PretendSystem`; `rename` also sets the name on the network (`hostname1`); `about` gives the real system and free space. `services.real_services(settings, apps) -> list[Service]`, used in `core/__main__.py`. Installed apps appear in "Start app" without a restart.
- `core/services.py`: when a state that was fine fails, apps that watch it are told. Today that news is dropped, so an open Settings would not notice a service dying. Agreed with the controls chat: `{"type": "event", "name": "music", "error": "<text>"}` in place of `value`, only to apps that watched the service, once per failure, and again when the text changes; also when the first answer was an error already. The next good state is an ordinary event.
- **Order:** today's library reads `value` of every event, so this message would crash a watching app. The core part gets its own commit, and the branch is not handed over for `main` until the controls chat's library part is merged with it.

- [ ] **Step 1:** Write the failing tests.
```python
def test_real_and_pretend_have_the_same_calls_and_states()      # names, permissions, own, keys and types
def test_core_starts_with_every_part_missing()                  # screen, menu and power still work
def test_switching_off_takes_two_seconds_at_most()              # with hanging services
def test_rename()
def test_watching_app_hears_that_a_service_died_and_came_back()
```
- [ ] **Step 2 to 4:** Fail, implement, pass everywhere.
- [ ] **Step 5:** `docs/apps/README.md`, `docs/apps/protocol.md`, `docs/hardware-test.md`.
- [ ] **Step 6:** Commit `feat: Shuffy OS uses the real services`. Tell the three other chats.

### At the end
One independent review of the whole branch, one round of fixes, everything on Mac and Linux once more. Then a message to the chat that merges.
