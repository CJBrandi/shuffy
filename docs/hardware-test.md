# The first real shuffy: what to check

Shuffy OS was tested with the real Linux programs, but on pretend radios and a pretend sound card. These points need the real thing. Do them in this order. **Put headphones on your ears only after point 3.**

## Sound
1. Without headphones: start shuffy, play a song, pause. No message appears.
2. Headphones on the table, volume at its lowest. Turn it up slowly. It gets louder evenly, and at 0 % there is silence.
3. Restart shuffy while music plays, and pull out and put back the power. It never starts loud, and never plays by itself.
4. Wear them. 30 %, the start value, is comfortable. 100 % is loud but not painful. The limit is 9 dB below full, and it is a guess: write down what fits your headphones.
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

## Battery and speed
17. Time from switching on to the menu, and from the first click on Music to the first sound.
18. How long the battery lasts: jack with the radios off, and Bluetooth.
