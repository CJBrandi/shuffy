# The first real shuffy: what to check

Shuffy OS was tested with the real Linux programs, but on pretend radios and a pretend sound card. These points need the real thing. Do them in this order. **Put headphones on your ears only after point 3.**

## Installing and starting
Do this first, without headphones. Write down each number.

- **A finished card**, see [install.md](install.md). Hold the knob, let go when the screen lights up. It stays on, does not restart, and the menu comes. How long did the first start take, and how long the second? The aim is 25 seconds.
- The same with an interface like SPI switched on in Imager. It probably goes off once: write down what happens.
- **The one command** on a card with Raspberry Pi OS Lite. Then `sudo poweroff`, and start it with the knob.
- After 5 minutes in the menu, over SSH: `systemd-cgtop -b -n 2 -d 60`. `shuffy.service` should use less than 1 % of one core and less than 60 MB.
- The limit for the memory of apps: `cat /sys/fs/cgroup/cgroup.controllers` has the word `memory`.
- An app with the permission `network` that opens a connection to `127.0.0.1`, port 6600: it is refused.
- An app that crashes, and one that never answers: shuffy says so and goes back to the menu.
- Switch off with the knob. Hold it, let go: the power is really off, not only the screen.
- Pull the power while an app is being installed. After the next start the menu is there, and the app is there whole or not at all.
- `sudo shuffy update --shuffy`, then off and on. Last of all `sudo shuffy uninstall`.

## Sound
1. Without headphones: start shuffy, play a song, pause. No message appears.
2. Headphones on the table, volume at its lowest. Turn it up slowly. It gets louder evenly, and at 0 % there is silence.
3. Restart shuffy while music plays, and pull out and put back the power. It never starts loud, and never plays by itself.
4. Wear them. 30 %, the start value, is comfortable. 100 % is loud but not painful. The limit of everything together is 9 dB below full; music alone reaches 11.5 dB below. It is a guess: write down what fits your headphones.
5. Turn the knob fast while music plays. No crackling.
6. Play for an hour. No gaps, and shuffy does not get hot.

## Wi-Fi
7. Search. Your network is in the list, with a plausible strength.
8. Join with a wrong password, then with the right one. The wrong one says "Wrong password". With WPA3 that takes about 25 seconds.
9. Carry it to the edge of the range and out of it, and come back. It connects again by itself.
10. Switch Wi-Fi off and on. Switch shuffy off and on. It knows the network.

## Bluetooth headphones
11. Search, connect, play. The volume starts at 20 %. **How loud 20 % and 100 % are depends on the headphones, and nobody can know it before.** Try 20 % on the table first.
12. Turn it down while it is loud. It should be quieter within a second: about half a second in the test, plus what the headphones need.
13. Switch the headphones off while music plays. It pauses, and nothing comes out of the jack. Switch them on: they connect by themselves.
14. Pair a second pair. The first one is let go, and the volume starts low again.
15. Walk ten steps away, and put shuffy in a pocket. Write down where it starts to stutter.

## Both at once
16. The Pi has one antenna for Wi-Fi and Bluetooth. Search for Wi-Fi and copy a song over Wi-Fi while music plays over Bluetooth. Short gaps are possible. Write them down.

## Sounds and files of apps
19. With a test app that has `sound`: its tone at 30 % is about 10 dB quieter than music at 30 %, never louder, also as the very first sound after switching on. A short tone is heard at all, and not late by more than a moment.
20. A tone while music plays on the jack: both are heard. Over Bluetooth the tone is not heard and the music goes on; without music it is heard.
21. An app with `files-write` saves a song into `music/`: it shows up in Music. Over SSH the file can be read and deleted by your user.
22. `app.pick_file(".txt")` with a file copied over SSH into `/srv/shuffy`: it is listed and opens.

## Battery and speed
17. Time from switching on to the menu, and from the first click on Music to the first sound.
18. How long the battery lasts: jack with the radios off, and Bluetooth.
