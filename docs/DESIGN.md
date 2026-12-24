# shuffy: design (rev 0.6, 2026-12-22)

A pocket computer around a Raspberry Pi Zero 2 W that starts life as a music player: DAC with its own headphone amplifier, 7-pin OLED, rotary encoder, battery, charging, printed case.
**This file is the source of truth for pins, positions and heights.** Units mm.

## Rules
- Easy to solder at home with a normal iron: every joint is through-hole, except two big solder-blob jumpers.
- No separate on/off switch. Hold the encoder to power on; software powers off.
- **One USB opening only: the USB-C port of the charger, on the top long edge.** It charges and it powers. Nothing is ever plugged into the Pi's own power port once shuffy is built.
- Bare board only, no factory assembly.
- **Held sideways. Screen on the left, knob on the right, seen from the front. The power port on the TOP long edge. Headphone jack on the LEFT side.**
- **Not longer than a Flipper Zero (100.3 mm).** A little chunky is fine.
- It will get a whole OS later; music comes first. So: spare Pi pins on J3, and the microSD card can be changed without opening the case.
- Cheap: **at most $55** (2026-12-22), not counting the Pi and the battery, from well-known shops only, with shipping counted, no Pirate Audio. Rev 0.5's sound board (Adafruit 6309), power board (6106) and 4-pin screen are sold out, so rev 0.6 uses parts that were in stock that day. That cost the battery percentage, but kept the custom board and very few loose wires.
- The board must stay inside JLCPCB's published limits (`check.py`, "factory limits"): slots at least twice as long as wide, printed lines 0.15, printed text 1.0 high, holes 0.45 apart.

## Modules
| Ref | Part | Job |
|---|---|---|
| J1 | Pi Zero 2 W with ordinary 2x20 male header | behind the board; its pins come forward through the board and are soldered |
| U1 | Adafruit 6250, PCM5102A | I2S DAC, line level only (made for loads of 1k and more). Its own jack stays unused inside the case |
| U4 | NJM4556AD, DIP-8 | headphone amplifier, two channels |
| C1, C2, C7 | 1 uF ceramic, 5 mm legs (TDK FG28X7R1E105KRT00) | input coupling; supply of U4 |
| C3-C6 | 220 uF 6.3 V, 6.3 x 7 mm (Panasonic ECE-A0JKA221) | output coupling L and R, VREF, +5V |
| R4-R11 | 33k and 10k, 1/4 W | gain, VREF, output bleeders |
| J2 | Same Sky (CUI) SJ1-3523N 3.5 mm jack, through-hole | headphone jack on the left edge |
| J3 | 8 empty holes | spare: 3V3, GND, SDA, SCL, GPIO5, 6, 12, 13 |
| U2 | Adafruit 4410 USB-C charger, 22.86 x 19.05 | charges the battery: 0.1 A, or 0.5 A with its solder jumper closed (BUILD.md asks for that). Only G and BAT are connected. No separate power path: the player runs from the battery while it charges. Its battery socket stays unused |
| U3 | Adafruit 4654 MiniBoost, TPS61023, 11.43 x 17.78 | makes 5 V for the Pi from the battery. EN switches it |
| DS1 | Inland KS0056 (Keyestudio): 1.3" 128x64 OLED, SH1106, 7 pins, SPI, about 35.5 x 33.5 | display. Pins: GND VCC CLK MOSI RES DC CS. IIC/SPI is chosen by a tiny part on its back |
| SW1 | Bourns PEC11R-4215F-S0024 (EC11 size): push switch, 15 mm D shaft. The shaft length counts from the top of the 6.5 mm body | control and power button |
| BT1 | 3.7 V Li-po with built-in protection, 2000 mAh: an LP803860 (60 x 38 x 8.0 mm; at most 63 x 39 x 8.3 with its protection board), long side along X | wires to two pads of 4.6 x 6.0, side by side on the bottom edge |
| D2, D3 | 1N4148 | "or" of button and latch |
| R1 4.7k, R2 10k, R3 33k | 1/4 W | see below |
| JP1, JP2 | solder-blob jumpers | choose the display's power pin order |

## Nets
- **+5V** = U3 5V output = Pi header pins 2, 4 = U1 VIN = U4 pin 8.
- **VBAT** = BT1+ = U2 BAT = U3 VIN = SW1 S1.
- **BTN** = SW1 S2 = D2 anode = R2.  **BTN_SENSE** = R2 (10k) / R3 (33k to GND) = GPIO23. High = pressed: 2.07 V at worst (3.2 V cell, Pi pull-down on; the Pi needs 1.6 V), 3.30 V at most.
- **BOOST_EN** = U3 EN = D2 cathode = D3 cathode = R1 (4.7k to GND). The module has 100k from EN up to the battery, so R1 keeps EN near 0.2 V when idle.
- **LATCH** = GPIO24 = D3 anode. High = stay on.
- **Headphones:** U1 OL/OR = LINE_L/R - C1/C2 - R4/R5 (33k) - SUM_L/R = U4's inverting inputs; R9/R8 (10k) back from OUT_L/R; both + inputs on VREF. OUT_L/R - C3/C4 - HP_L/R = J2 tip / ring, with R10/R11 (10k) to GND. J2 sleeve = GND.
- **VREF** = half of +5V, from R6/R7 (10k each) and C5.
- Gain 10/33 = 0.3, on purpose: the DAC gives 2.1 V rms at most, U4 on 5 V can only swing about a volt. So at most about 0.63 V rms, 12 mW into 32 ohm. **Calculated only.** Hiss, pops at power-on and loudness are not tested. Bass: C3/C4 with 32 ohm roll off below about 23 Hz.
- U1's DEMP, FILT, SCK, MUTE, FMT, 3V: soldered, not connected. The module's own 10k resistors set them (sound on, I2S, clock made inside).
- **+3V3** (Pi) = display. U1 makes its own 3.3 V.
- SPI0: CLK GPIO11, MOSI GPIO10, CS GPIO8, plus DC GPIO25 and RES GPIO22 = DS1.
- I2C1: SDA GPIO2, SCL GPIO3, only on J3.

## Pi pins
| Header pin | GPIO | Net |
|---|---|---|
| 1, 17 | | +3V3 |
| 2, 4 | | +5V |
| 6 9 14 20 25 30 34 39 | | GND |
| 3 / 5 | 2 / 3 | SDA / SCL |
| 11 / 13 | 17 / 27 | ENC_A / ENC_B (encoder common to GND, pull-ups inside the Pi) |
| 12 | 18 | I2S_BCLK |
| 35 | 19 | I2S_LRCLK |
| 40 | 21 | I2S_DOUT (to DAC DIN) |
| 15 | 22 | OLED_RES, low = reset |
| 16 | 23 | BTN_SENSE, high = pressed |
| 18 | 24 | LATCH, high = stay on |
| 19 / 23 / 24 | 10 / 11 / 8 | OLED_MOSI / OLED_CLK / OLED_CS |
| 22 | 25 | OLED_DC |
| 29 / 31 / 32 / 33 | 5 / 6 / 12 / 13 | free, on J3 |

## Power behaviour
- **On:** holding the encoder raises BOOST_EN; the Pi starts; its firmware sets GPIO24 high from config.txt (`gpio=24=op,dh`, a second or three). Letting go earlier just switches off again.
- **After start:** only the knob can have started the Pi, with or without a charger, so software always goes to the player.
- **GPIO24 belongs to the firmware (high) and the shutdown hook (low). No program may open it:** gpiozero drives a pin low when it claims it and turns it into an input when it exits, and either would cut the power.
- **Off:** software shuts Linux down; the last shutdown step drives GPIO24 low. Power goes when the button is also released.
- **Crash or reboot:** GPIO24 falls, so the power goes off unless the knob is held. This is also so on the charger.
- **Charging** works with the Pi on or off, and needs no software. Red light on U2 = charging, green = full, both seen through a slot in the back of the case. While shuffy runs, the charger cannot tell the player's current from the battery's, so green may never come on; charge it switched off now and then.
- **No battery reading.** Nothing on the board measures the cell. When it is empty the protection circuit or U3 cuts the power without warning, in the middle of whatever Linux is doing. A read-only root file system (raspi-config, overlay) would protect the card.
- **Never power the Pi through its own USB port once it is built in:** that would push 5 V backwards into U3's output. The case closes that port, and the board says so.
- The TPS61023 can stall if it has to start into a load above about 200 mA. Not tested with a real Pi.
- Off, R1 with the 100k on U3 draws roughly 40 uA, plus a few for the modules (calculated, not measured). The cell's own self-discharge is then likely the larger loss.

- **First set-up:** the software goes onto the card while the Pi is still loose and powered through its own port. A Pi already built in needs `gpio=24=op,dh` in config.txt before it can stay on.

## Geometry (world frame)
Seen from the front (screen side), held sideways. X 0 = left edge of the board, X right. Y 0 = bottom edge of the board, Y up. Z 0 = Pi underside, Z towards the front.
- **Board:** L-shaped, 1.6 thick, Z 3.9..5.5. X 0..95, Y 0..55, minus the corner X > 29, Y > 32.1 (there the Pi's USB and HDMI sockets are taller than the 2.5 gap). Outer corner radius 2, inner corner 1.5. Notch for the jack nose in the left edge: X 0..1.2, Y 45.5..50.5. Two holes d2.6 at (26.41, 51.55) and (26.41, 33.77) for the pegs of the printed charger seats.
- **Pi:** X 30..95, Y 25..55, Z 0..1.4 (the model we check with is 1.6 thick, so -0.24..1.36), component side to the front, USB edge up. Holes d2.75 at (33.5, 51.5) (91.5, 51.5) (33.5, 28.5) (91.5, 28.5). On its top edge (Y 55): USB **power centre X 41.0**, USB data X 53.6, mini HDMI X 82.6. microSD on its right edge, centre Y 38.1, card sticks out to X 97.
- **Header:** pin 1 at (86.63, 29.77), pin 2 at (86.63, 27.23), then -2.54 in X. Plastic 2.5 tall between Pi and board. Pins end at Z 9.9 in front, and stick out behind the Pi, sharp, to Z -1.6.
- Leads behind the board trimmed to at most 1.7, so nothing lower than Z 2.2 (apart from the Pi, U2 and U3). Leads of U2 and U3 in front likewise.

Parts (modules sit on 2.5 header plastic; heights are above the board's front, Z 5.5, except U2 and U3):
| Part | X | Y | Highest point |
|---|---|---|---|
| J2 headphone jack, nose to the left | 1.2..12.2, shoulders from 0, nose from -1.8 | 42..54, nose centre 48.0 | 5.0, nose d6 centred 2.5 above the board (Z 8.0) |
| J3 spare holes, reached from the front only | 42.11 + 2.54 n | 2.2 | nothing fitted |
| DS1 display, upside down, 7 pins at Y 3.3: pin 1 X 25.62, then -2.54 each (GND VCC CLK MOSI RES DC CS) | 0.3..35.7 | 1.8..35.3 | 4.0 printed spacer + its own 2.5 pin strip: display board 6.6..7.8 (Z 12.1..13.3), glass top 9.3 (Z 14.8). Parts on its back hang down 1.2, to Z 10.9 |
| display glass | 0.7..35.3 | 6.8..29.8 | Z 14.8 |
| display picture area | 3.3..32.7 | 8.8..23.5 | |
| JP1, JP2, under the display | 29.8..34.6 | 26.3..31.5 | flat |
| BT1 battery wires, pads 4.6 x 6.0, holes 1.5 | 30.0 (+), 36.0 (-) | 3.5 | solder up to 1.7 on both sides. Below the battery's edge (Y 8.2), so nothing covers them from behind |
| U4 amplifier, notch to the right | 10.8..20.4 | 24.3..32.7 | 4.8 (under the display, which hangs down to Z 10.9) |
| C7, bent flat | 23.8..29.4 | 26.2..30.8 | 2.7 |
| R6-R11 | 0..11 | 14.6..30.7 | 2.4 |
| R4, R5 / C1, C2 | 30.2..35.4 / 36..38.6 | 14..24 / 8.7..22.3 | 2.4 / 7.3 |
| C3-C6 | 13.9..27.1 | 36.4..49.7 | 7 (at most 7.5) |
| U1 DAC, its unused jack points left | 41.2..71.7, jack to 39.2 | 5.2..25.5 | 9.0 (Z 14.5) |
| SW1 encoder, centre (80.5, 18.5) | 73..88.5 | 11.7..25.3 | body 6.5 (copies 7), neck M7 to 11.5 (Z 17.0), shaft d6 to 21.5 (Z 27.0), flat from Z 20.0. Tab slots 3.8 x 1.9 at 5.9 above and below the centre |
| D2 D3 R1 | 74..84 | 1..10.3 | 2.4 |
| R2 R3 | 89.6..94.8 | 13.2..22.8 | 2.4 |
| **U2 charger, on the BACK**, USB-C at the top edge (centre X 19.4) | 9.9..28.95; pins at 12.44 | 31.23..54.09, USB-C to 55.2; pins G 40.1 and BAT 37.6 | reaches back to Z -5.0 (battery socket) |
| **U3 boost, on the BACK** | 10.92..28.7; pins at 26.2 | 12.07..23.5 | reaches back to Z -3.7 (coil) |

**Order of assembly**, so that every joint can be reached: small parts and solder blobs, U1, J2, SW1 (all from the front, soldered on the back), then U2 and U3 (from the back, soldered on the front), then the Pi, then the display (soldered on the back), last the battery.

The display sits upside down with its pins at the bottom, because U2 and U3 cover the back of the board where pins at the top would be soldered. Software turns the picture (`OLED_ROTATE = 2`).

## Case
Outside 100.0 x 60.0 x 30.8: X -2.5..97.5, Y -2.5..57.5, walls 2, 0.5 gap to the board. The knob stands 11.6 mm further out.
Z: back outside -13.5, floor inside -12.0, battery at its biggest -12.0..-3.7 (X 30.85..93.85, Y 8.5..47.5; pocket Y 8.2..47.8), plate over it -2.75..-1.95 (0.95 room for swelling; the sharp header ends reach -1.6), parting line 8.0, front inside 15.5, front outside 17.3. The window's sides slope outwards 1 mm.
Openings: on the top edge only U2's USB-C at X 19.4 (on purpose; all three Pi sockets are closed, with 0.75 deep pockets inside for them) and four vents; headphones on the left; microSD on the right; a slot in the back at X 26.6, Y 36.9..39.6 for the charger's two lights.
**No screws.** Six snap catches: left Y 8 and 37.5, right Y 8.4, top X 31.2 and 63.6, bottom X 64. The Pi stands on two posts, with printed pins (d2.3) in its holes at (33.5, 51.5) and (91.5, 51.5); posts in the front hold it down. U2 rests on two printed seats with pegs, and on shelves and stops in the back that take the push of the cable.
The display's pin side rests on a 4.0 mm spacer, its upper end on a small printed bridge. The Pi's corners are assumed rounded (r 3), as in its drawing.

The tightest gap between real parts is 0.25 mm, between the Pi and U2.

## Fit check with real part models
`assembly/check.sh` puts the makers' 3D models of all parts on the finished board and tests every solid against every other solid, the board and the printed files. `assembly/README.md` lists where each model comes from.
