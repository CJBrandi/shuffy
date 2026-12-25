# shuffy controls, menu, settings and typing: design

2026-12-25. Status: **approved by the owner.** Step 1 (knob, menu, splash, typing) is built and runs in the simulator.
Changed on 2026-12-25 at the owner's request: Music opens on a choice of playlists, artists and all songs.
Fills the gap left open in `2026-12-25-shuffy-app-platform-design.md` ("the controls are decided separately"). Where the two differ, this one wins: on the inputs, the home list, and what opens after boot.
Lines marked **(call)** are details filled in while writing this up, not shown to the owner one by one.

## Intent
shuffy is a pocket computer with one knob that turns and clicks. Everything, typing included, must be easy with that knob, and music comes first.

**Failure would be:** an app the owner cannot leave; music that is awkward to pause or skip; a Wi-Fi password so tedious that nobody enters it.

**Not here:** new hardware, touch, several apps at once, word prediction.

## Approaches
| Typing | Turn steps per letter* | Clicks | |
|---|---|---|---|
| One long row, A-Z and 0-9 | 8 to 9 | 1 | Simple, slow |
| **Groups like phone keys (chosen)** | about 3 | 2 | Familiar, far less turning |
| Six larger groups | about 3 | 2 | No faster, unfamiliar |

*Simulated for letters and digits only. The extra tiles (space, ABC, symbols, Done) add a little.

Leaving a bad app: a time limit on answering `back` would also punish slow apps, so a longer hold that apps never see was chosen.

## Controls
| | Music | Menu and other apps |
|---|---|---|
| Turn | Volume while a song is shown, move in lists | Move |
| Click | Pause or play, select in lists | Select |
| Double click | Next | Up to the app |
| Triple click | Previous | Up to the app |
| Hold 0.6 s | Back one level: song, list, Music, menu | Back one level, stops at the menu |
| Hold 3 s | Straight to the menu | Same. On the Power tile: power off |
| Hold 10 s | Power off | Power off |

- Holds act while the knob is still down, each once.
- Double and triple clicks cost waiting time (0.3 s after a release), so only an app that uses them gets it. Elsewhere a click acts on release.
- Turning while the knob is pressed does nothing, so a wobble during a click cannot change the choice. **(call)**
- The press that switches shuffy on counts as nothing, however long.
- From 3 s on the screen counts down: "Keep holding: off in 7".
- On the Power tile the 3 s only count if the hold began there. A long hold that started in an app must not switch shuffy off at 3 s just because Power was the last tile chosen.
- Power off is a clean Linux shutdown. Power goes once it has finished and the knob is released. If Linux itself hangs, the knob cannot switch shuffy off.

### Inputs
`move`, `select`, `double`, `triple`, `back` go to the app in front. `home` (3 s) and `power_off` (10 s) stay in the core. An app that has nothing to go back to ends on `back`.

## Boot
Splash "Shuffy OS" for at least 1.5 s **(call)**, kept until Music has drawn its first picture. Without Music: the menu. The screen is dark until Linux has started the core.

## Menu
One row of tiles. The chosen one is in the middle, its name below. The row has ends. Order: Music, Apps, Settings, other apps by name, Power. An app may bring a 24x24 one-colour `icon`; without one its first letter is shown. **(call)**

```
        +------+  +======+  +------+
        |  ♪   |  || ▤  ||  |  ⚙   |
        +------+  +======+  +------+
                    Apps
```

## Music
Opens on a list: Now playing (if a song is loaded), Shuffle all, Playlists, Artists, All songs. Choosing a song plays its list from there and shows the playing screen. Details: `docs/superpowers/plans/2026-12-25-shuffy-music-and-settings.md`.

## Typing
```
 Wi-Fi password
 hell_
 ghi  jkl [mno] pqrs tuv
          m n [o]
```
- Row, going round: `abc def ghi jkl mno pqrs tuv wxyz 01234 56789 space ABC #+= Done`. It starts on `abc`, so Done is one step to the left.
- Click a group, turn to the character, click. The row stays on that group.
- `ABC`: once = next letter is a capital, twice = all capitals, three times = off.
- `#+=`: the same with symbols. All 95 printable ASCII characters can be typed.
- Hold: from characters to groups; from groups, delete the last character; with no text, leave without saving.
- Text is shown as typed, passwords too. **(call)**

## Settings
| Page | Does |
|---|---|
| Bluetooth | Find, pair, connect, forget headphones. Sound moves to them on connecting and back to the jack on disconnecting |
| Wi-Fi | Networks with strength, password, forget, on/off |
| Volume, start app | As in the platform design |
| Device name | 1 to 20 characters. The network name is made from it ("CJ's Shuffy" gives `cjs-shuffy.local`); the page shows the new address first |
| About | Version, system, storage, address, update check only when asked |

- Every search and connection shows that it is busy, can be left with hold, and ends in a clear message.
- The knob sets the volume on either output. The present volume limit was calculated for the wired jack only and does **not** protect ears on Bluetooth headphones: they need their own limit and a low starting volume, worked out with the sound step.
- Wi-Fi and Bluetooth share one radio; sound may stutter during a large download.
- Settings asks the core for these changes. Ordinary apps cannot rename the device or pair.

To confirm before building: BlueZ with bluez-alsa on both system versions, and its memory and processor use on a real Pi Zero 2 W.

## Order of work
1. Knob, menu, splash, power, typing. Works in the simulator.
2. Music and Settings screens on the app library, with pretend radios in the simulator.
3. Real Wi-Fi, Bluetooth sound, device name. Together with step 3 of the platform design.

## Testing
All of steps 1 and 2 on a computer with a pretend clock and in the simulator. Hold times, click feel, text size and Bluetooth sound can only be judged on a real shuffy; **nothing is called working on hardware until then.**
