# What the real services say to Linux

For the emulator, which imitates these parts. Belongs to `2026-12-25-shuffy-real-services.md`.

Status: **sections 1 and 2 are built** (`software/shuffy/services/music.py`, `volume.py`), tested with a pretend MPD and ALSA only. The rest is a draft without code. Written from documentation and from memory. **[?]** still has to be confirmed on real Linux. When the code differs, this file is changed in the same commit.

Not used: `nmcli`, `bluetoothctl`, `hostnamectl`, `timedatectl`, `alsactl`, `python3-dbus`, GLib.

## 1. MPD
`config.MPD_HOST` and `MPD_PORT`, two connections: one for commands, one for `idle`.

- Commands: `status`, `currentsong`, `listallinfo`, `listplaylists`, `listplaylist "<name>"`, `update`, `clear`, `add "<file>"`, `play <pos>`, `pause 0|1`, `stop`, `clearerror`, `idle player playlist output database stored_playlist`, `outputs`, `enableoutput <id>`, `disableoutput <id>`, `command_list_begin`, `command_list_end`, `close`
- Fields of a song: `file`, `Title`, `Artist`, `duration` (`Time` if it is missing), `Pos`, `Id`
- Fields of `status`: `state`, `song`, `elapsed`, `duration`, `playlistlength`, `error`
- Outputs: `wired` and `bluetooth`. Exactly one is enabled.
- `add` comes in lists of up to 500. A missing file must give `ACK [50@<which one of the list>]`, and those before it must stay added: shuffy goes on behind it.
- `idle` also reports what changed since that connection was made.
- If the output cannot be opened, `play` is answered with `OK`, and then `status` has `state: pause` and an `error`.
- Also in `status`: `updating_db` while MPD is still looking for songs.
- Not used: `next`, `previous`, `noidle`, `setvol`, `random`, `find`, `list`, `lsinfo`, `seek`, `albumart`
- Handled specially: `ACK [50@...]` (no such song or playlist), connection refused or closed, `error` in `status` (sound card gone)

## 2. Programs
Bare name, argument list, no shell.

| Arguments | |
|---|---|
| `systemctl start mpd` | also when it runs already |
| `systemctl poweroff` | as today |
| `aplay -q -D shuffy -t raw -f S32_LE -r 48000 -c 2 -` | one silent sample: 8 zero bytes on standard input. Also `-D shuffy_bluetooth` |
| `amixer -q -c sndrpihifiberry cset "name='Shuffy Playback Volume'" <0-255>` | the single quotes are part of the argument |
| `amixer -c sndrpihifiberry cget "name='Shuffy Playback Volume'"` | the line `  : values=120,120` is read |

The last two also with `Shuffy Bluetooth Playback Volume`.

- A control does not exist until `aplay` or MPD has opened its device once. Then it starts at 255.
- 0 is silence. 1 to 255 is -60 to -9 dB, in equal steps.
- MPD has no volume of its own (`mixer_type "none"`), so the ALSA level is the only one.
- Percent on the screen: 2 % = -58.8 dB, 10 % = -43.7, 30 % = -31.3, 50 % = -23.7, 100 % = -9.0.
- Without a sound card `aplay` and `amixer` end with 1. If `amixer` fails or reads back something else, there must be no sound at all.

## 3. D-Bus
System bus: `DBUS_SYSTEM_BUS_ADDRESS`, otherwise the standard socket. Client: jeepney.

**The bus:** `Hello`, `AddMatch`, `GetNameOwner`, signal `NameOwnerChanged`. Everywhere: `Properties.Get`, `GetAll`, `Set`, signal `PropertiesChanged`.

**`org.freedesktop.NetworkManager`**

| Interface | |
|---|---|
| `NetworkManager` at `/org/freedesktop/NetworkManager` | `GetDevices`, `AddAndActivateConnection`, `ActivateConnection`, `DeactivateConnection`; `WirelessEnabled` (read, write) |
| `.Device` | `DeviceType` (2 = Wi-Fi), `State`, `StateReason`, `ActiveConnection`, `Ip4Config`; signal `StateChanged(new, old, reason)` |
| `.Device.Wireless` | `RequestScan({})`, `GetAllAccessPoints`, `LastScan`, `ActiveAccessPoint` |
| `.AccessPoint` | `Ssid` (bytes), `Strength`, `Flags`, `WpaFlags`, `RsnFlags` |
| `.Settings` | `ListConnections` |
| `.Settings.Connection` | `GetSettings`, `Update`, `Delete` |
| `.IP4Config` | `AddressData` |

- State 100 is connected, 120 is failed. Reason 7 (no secrets) is a wrong password **[?]**, 53 is network not found, 5 and 15 to 17 are no address.
- `RequestScan` refused because the last search was a moment ago: ignored **[?]**
- Whether there is internet behind the network is not looked at.

**`org.bluez`**

| Interface | |
|---|---|
| `ObjectManager` at `/` | `GetManagedObjects`, signals `InterfacesAdded`, `InterfacesRemoved` |
| `AgentManager1` at `/org/bluez` | `RegisterAgent(path, "NoInputNoOutput")`, `RequestDefaultAgent` |
| `Agent1`, ours, called by BlueZ | `RequestAuthorization`, `AuthorizeService`, `Cancel`, `Release` |
| `Adapter1` | `Powered` (read, write), `SetDiscoveryFilter`, `StartDiscovery`, `StopDiscovery`, `RemoveDevice` |
| `Device1` | `Address`, `Name`, `Alias`, `UUIDs`, `Paired`, `Trusted` (write), `Connected`; `Pair`, `Connect`, `Disconnect` |

- Only devices with UUID `0000110b-0000-1000-8000-00805f9b34fb` (plays sound) are shown.
- Handled specially, all `org.bluez.Error.`: `AuthenticationFailed`, `AuthenticationRejected`, `AuthenticationTimeout`, `ConnectionAttemptFailed`, `Failed`, `NotReady`, `InProgress`, `AlreadyExists`

**`org.bluealsa`** at `/org/bluealsa`: `GetManagedObjects`, `InterfacesAdded`, `InterfacesRemoved`; `PCM1` with `Device` and `Transport` **[?]**. It appears shortly after `Device1.Connected` and goes away with the headphones.

**`org.freedesktop.hostname1`** at `/org/freedesktop/hostname1`: `SetStaticHostname(name, false)`, `SetHostname(name, false)`

## 4. Paths
Each is one named `Path` constant, opened with `Path` or `open()`.

| | |
|---|---|
| `config.MUSIC_DIR` | `/srv/music`, with `playlists/*.m3u` in it. Today a plain string; becomes a `Path` |
| `--data` | `/var/lib/shuffy` |
| `store.DEVICE` | `/etc/shuffy-device` |
| `/etc/os-release` | name of the system, for "About" |
| `config.MUSIC_DIR`, free space | `shutil.disk_usage(path)`, which is **not** `Path` or `open()`: please translate this one too |

## 5. Failures to imitate
Wrong Wi-Fi password, network out of range, no internet, headphones going away while playing, pairing refused, MPD stopped, no sound card, full card. Also: headphones that connect but never get a sound connection; MPD or NetworkManager restarting while in use; `amixer` failing.
