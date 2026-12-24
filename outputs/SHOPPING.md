# shuffy shopping list (one player, board rev 0.6)

Prices and stock read on the shops' own pages on **2026-12-22**, unless marked *estimate*. Nothing has been ordered.
Stock changes: **check that every line is in stock before you pay for any of it.** The board only fits exactly these parts.

## What it costs
| | One player, counting 1 of the 5 boards | Money you pay now |
|---|---|---|
| DigiKey parts | $24.22 | $24.22 |
| DigiKey tariff | $1-3 *estimate* | $1-3 |
| DigiKey shipping, USPS Ground Advantage | $4.99 | $4.99 |
| Screen, Micro Center | $7.99 | $7.99 |
| Boards from JLCPCB, shipping and import tax included | about $6 | about $28-30 (5 boards) |
| **Total before sales tax** | **about $44-46** | **about $67-70** |

**You pay more up front than one player costs**, because 5 boards is the least you can order and their shipping is $25.68. Share the other four.

**Not counted above:** the Raspberry Pi Zero 2 W with its 2x20 header, a protected LP803860 battery (3.7 V, 2000 mAh), and a microSD card (16 GB or more, $6.99 at Micro Center).

## 1. DigiKey, one order
| Maker's part number | What it is | Qty | Each | Total |
|---|---|---|---|---|
| Adafruit **6250** | DAC, PCM5102 | 1 | $4.95 | $4.95 |
| Adafruit **4410** | USB-C charger | 1 | $5.95 | $5.95 |
| Adafruit **4654** | 5 V boost, MiniBoost | 1 | $3.95 | $3.95 |
| **NJM4556AD** | headphone amplifier chip, 8 legs | 1 | $1.43 | $1.43 |
| Panasonic **ECE-A0JKA221** | C3-C6, 220 uF 6.3 V, 6.3 x 7 mm. Taller ones do not fit | 4 | $0.31 | $1.24 |
| TDK **FG28X7R1E105KRT00** | C1, C2, C7, 1 uF, legs 5 mm apart | 3 | $0.31 | $0.93 |
| Same Sky **SJ1-3523N** | headphone jack. Not SMT, not -3524N or -3525N | 1 | $1.20 | $1.20 |
| Bourns **PEC11R-4215F-S0024** | knob switch, 15 mm shaft | 1 | $2.95 | $2.95 |
| **1N4148** (1N4148-TAPCT-ND) | D2, D3 | 2 | $0.26 | $0.52 |
| **CF14JT10K0** | 10k: R2, R6-R11 | 7 | $0.10 | $0.70 |
| **CF14JT33K0** | 33k: R3, R4, R5 | 3 | $0.10 | $0.30 |
| **CF14JT4K70** | 4.7k: R1 | 1 | $0.10 | $0.10 |
| | | | | **$24.22** |

- The cart starts on FedEx ($8.49). Change it to USPS Ground Advantage ($4.99).
- Pin strips: you need 20 straight pins (14 for the DAC, 4 for the boost, 2 for the charger). Adafruit says the 6250 comes with "some header" and the 4654 with "a small bit". Count them when they arrive.

## 2. Micro Center (in store)
| Part | Price |
|---|---|
| **Inland KS0056**, 1.3 inch OLED, 7 pins, set to SPI | $7.99 |

It also sells the Adafruit 4410, for $5.99.

## 3. Boards: JLCPCB
Upload `shuffy_gerbers.zip`: 2 layers, 1.6 mm, 95 x 55 mm, 5 pieces, everything else as offered. Shipping: **UPS Express Saver (DDP)**. DDP means the seller pays the import tax.

Cheapest shipping with import tax handled, without Global Direct (live quotes, 5 boards):

| Shop | Boards | Shipping | Quote | With import tax, *estimate* | Per board |
|---|---|---|---|---|---|
| **JLCPCB, UPS Express Saver (DDP)** | $2.00 | $25.68 | $27.68 | **$28.38-29.53** | **$5.68-5.91** |
| PCBWay, SF Express (DDP) | $5.00 | $22.04 | $27.04 | $28.79-31.67 | $5.76-6.33 |

PCBWay's quote is 64 cents lower, but its page says duties are not included yet. They are a percentage of the board price, and its boards cost more. The estimate uses JLCPCB's range of 35-92.5 % for US orders. **The difference is small: look at the final total before you pay.**

## Check when parts arrive, before soldering
1. **Screen:** the pins must read **GND VCC CLK MOSI RES DC CS** (GND and VCC may be swapped). On its back the tiny part must sit at **SPI**, not IIC. Its board is about 35.5 x 33.5 mm. The pins come bent; `BUILD.md` says what to do.
2. **DAC:** the lower row must read VIN GND WSEL DIN BCK OL GND OR.
3. **Charger:** the row must contain G and BAT, next to each other. **Boost:** VIN G 5V EN.
4. **Battery:** at most **63 x 39 x 8.3 mm**, with a small protection board under the tape at the wire end. Never trust the wire colours. Measure plus and minus with a meter.
5. Hold each part on the bare board before you solder it.
