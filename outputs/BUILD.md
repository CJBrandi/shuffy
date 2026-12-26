# Building shuffy

Everything is through-hole except two solder blobs. Normal iron, thin solder, side cutters, a multimeter.

**Do the software first**, while the Pi is still a loose board: `software/README.md`, steps 1 to 3. After this build the Pi's own power port is closed off, and without the software shuffy switches off as soon as you let go of the knob.

**Front** = the side printed KNOB and DAC. **Back** = the side printed "Pi goes on this side". Hold it with the knob on the right.
**Keep the order below.** Some joints are covered by the next part. After every step cut the legs to 1.5 mm or less.

Pictures are in `pictures/`; the `render_...` ones show how it should look, with the real parts. Print the case parts first (`case/README.md`): you need three of them while soldering: `charger_seat`, `display_spacer` and `display_rest`.

1. **Two solder blobs, `A [] [] [] B` (front).** Look at your display's pins:
   - `GND VCC ...` (the Inland KS0056 in its maker's photos): join the middle pad to **A** on both.
   - `VCC GND ...`: join the middle pad to **B** on both.

   They end up under the display, so get them right now.
2. **Small parts** (`step1`), from the front, lowest first.
   - Resistors, either way round: R1 4.7k; R2, R6, R7, R8, R9, R10, R11 10k; R3, R4, R5 33k. The value is printed beside each.
   - **Diodes D2, D3: the stripe goes to the square pad.**
   - **Amplifier chip, marked 4556: the notch points right**, to the double line and the `1`.
   - C1, C2 (1 uF, small, either way round): upright, pushed down to the board.
   - C7 (also 1 uF): leave its legs a little long and **bend it flat to the right**. The display sits above it.
   - C3 to C6 (220 uF, round cans): **the long leg goes to the square pad, marked +**. The stripe on the can is minus. Push them down flat; anything over 7.5 mm tall hits the display.
3. **DAC** (`step2`), on normal pin strips in both rows (8 and 6 pins): black plastic between module and board, component side up. Its own jack points to the left; it stays unused.
4. **Headphone jack and encoder** (`step2`), pressed flat to the board. The jack's nose pokes out on the left. Solder the encoder's two big side tabs too, and cut any solder there flat: the Pi's black pin strip lies right beside one of them.
5. **Charger and boost board, on the BACK** (`step3`), both with the component side away from the board, soldered from the front.
   - **First, on the charger: close its small solder jumper with a blob.** It is on the component side, marked 500mA. Then it charges with 0.5 A; without it only 0.1 A, and a full charge takes about a day.
   - Charger (Adafruit 4410): USB-C pointing out of the top edge. Only two pins are used, `G` and `BAT`. Put the two printed `charger_seat` feet between the two boards first, their pegs in the two big holes. They carry the push of the cable, the two pins could not.
   - Boost (Adafruit 4654): four pins, `VIN G 5V EN`. The names on both boards must match.
   - The charger's white battery socket stays unused. Never plug in a second battery there.
6. **Pi, on the back** (`step4`), with its microSD card set up. Push its pins through from behind until the board rests on the black plastic: USB ports at the top, SD card on the right. Solder the 40 pins from the **front**. Trim the sharp pin ends behind the Pi to about 1.5 mm; the battery goes there.

   **Check with the meter on continuity, nothing plugged in:** `BAT+` to `BAT-` must not beep. Pi pin 2 to pin 6 must not beep. Pi pin 1 to pin 6 must not beep. A short chirp while the capacitors fill is fine.
7. **Display** (`step5`), **upside down: its pins at the bottom.**
   - **It must be set to SPI.** On its back are two small spots marked `IIC` and `SPI`. The tiny part must sit at `SPI`, as in the maker's photo. If it sits at `IIC`, move it.
   - **Its pins come bent sideways.** Straighten them with flat pliers, one at a time and only once, so they point straight back. If one breaks, take the strip off and solder on 7 straight pins.
   - Put Kapton or electrical tape over the joints of the charger, the boost board and the Pi first.
   - Slide the printed `display_spacer` over the pins, tape `display_rest` to the board near the top so the display's upper end lies on it, push the display in from the front, solder on the back. The pins may only just come through, so give each joint a little extra solder.
8. **Battery, last.** Unplug the charger. Cut the plug off **one wire at a time** and keep the ends apart; never let them touch. Check plus and minus with the meter. The two big pads on the bottom edge are for these wires. Put the wires in from the back and solder them on the back too (the display covers the front): plus into `BAT+` (square corners), minus into `BAT-` (round corners). Heat the pad for a few seconds before adding solder: big pads take longer to warm up. Finish one wire before you bare the other.
9. **Try it, before closing the case.** Hold the knob for about 5 seconds, let go, and wait half a minute for the screen. Turn the volume low before you put headphones on. Then plug in USB-C: the red light on the charger comes on. Last, hold the knob for 10 seconds: it says "Powering off" and must then switch off completely.
10. **Case:** `case/README.md`, from step 3.

The eight empty holes beside the headphone jack (J3) are spare Pi pins for later. Leave them empty.

## Using it
Hold the knob for about 5 seconds to switch on, then let go. The display stays dark while the Pi starts up, likely half a minute. To switch off, hold the knob 3 seconds for the menu, turn to Power and hold it 3 seconds again. Holding it 10 seconds switches off from anywhere. Charge through the USB-C port, the only opening on the top edge; it works with shuffy on or off. Two lights show through the slot in the back: red while it charges, green when it is full. A full charge takes roughly 4-5 hours when switched off (calculated, not measured). While it plays, most of the charger's 0.5 A goes to the player, so it charges very slowly.

## Good to know
- **There is no battery percentage and no warning.** When the battery is empty, shuffy just goes dark. Charge it when you put it away. Sudden power cuts can now and then damage files on the SD card; `software/README.md` says how to protect it.
- Restarting it switches it off instead, unless you hold the knob. Also on the charger.
- **Never plug anything into the Pi's own USB ports once it is built.** The case closes them.
- Switched off it uses very little (by the data sheets, far less than the battery loses by itself), so it should keep for months. Not measured.
- Never use a battery without a protection circuit, and don't leave the first charge unattended.
