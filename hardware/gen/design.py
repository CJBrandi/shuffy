# -*- coding: utf-8 -*-
"""shuffy board: single source for parts, nets and positions. See docs/DESIGN.md. Python 3.9 compatible.
World frame, mm: seen from the front (screen side), X 0 = left board edge, Y 0 = bottom board edge, Y up. The Pi's USB edge is the top, Y 55."""
import os
HERE = os.path.dirname(os.path.abspath(__file__))
NAME = 'shuffy'; REV = '0.6'; DATE = '2026-12-22'
W, H, RAD, BOARD_T = 95.0, 55.0, 2.0, 1.6
PI_X, PI_EDGE = 29.0, 32.1        # right of PI_X the board stops at PI_EDGE: above it are the Pi's USB and HDMI sockets, taller than the gap
JACK_Y, NOTCH = 48.0, (5.0, 1.2)  # headphone jack on the left edge; notch for its round nose
PEGS = [(26.41, 51.55), (26.41, 33.77)]      # holes for the printed charger seat, in line with the charger's own mounting holes

# ---------------------------------------------------------------- modules: (width, height, pins) in the maker's own frame
# (origin bottom-left, Y up, seen from the top). All from Adafruit's board files on GitHub.
def row(names, x, y, dx, dy, d=1.0): return [(n, x + i * dx, y + i * dy, d) for i, n in enumerate(names)]
MOD = {
    'DAC': dict(w=30.48, h=20.32, title='DAC', part='Adafruit 6250', pins=
        row(['VIN', 'GND', 'WSEL', 'DIN', 'BCK', 'OL', 'GND', 'OR'], 6.35, 2.54, 2.54, 0) + row(['DEMP', 'FILT', 'SCK', 'MUTE', 'FMT', '3V'], 8.89, 17.78, 2.54, 0)),
    # USB-C on the x = 0 edge. Its 5V, D- and D+ holes are left out here: they would end under the headphone jack, and nothing needs them
    'CHG': dict(w=22.86, h=19.05, title='CHARGER', part='Adafruit 4410', pins=row(['G', 'BAT'], 13.97, 16.51, 2.54, 0)),
    'BST': dict(w=11.43, h=17.78, title='5 V BOOST', part='Adafruit 4654', pins=row(['VIN', 'G', '5V', 'EN'], 1.905, 2.54, 2.54, 0)),
}
PI = {1: '3V3', 2: '5V', 3: 'GPIO2', 4: '5V', 5: 'GPIO3', 6: 'GND', 7: 'GPIO4', 8: 'GPIO14', 9: 'GND', 10: 'GPIO15', 11: 'GPIO17', 12: 'GPIO18', 13: 'GPIO27', 14: 'GND', 15: 'GPIO22', 16: 'GPIO23',
      17: '3V3', 18: 'GPIO24', 19: 'GPIO10', 20: 'GND', 21: 'GPIO9', 22: 'GPIO25', 23: 'GPIO11', 24: 'GPIO8', 25: 'GND', 26: 'GPIO7', 27: 'ID_SD', 28: 'ID_SC', 29: 'GPIO5', 30: 'GND', 31: 'GPIO6',
      32: 'GPIO12', 33: 'GPIO13', 34: 'GND', 35: 'GPIO19', 36: 'GPIO16', 37: 'GPIO26', 38: 'GPIO20', 39: 'GND', 40: 'GPIO21'}
GPIO = {'GPIO2': 'SDA', 'GPIO3': 'SCL', 'GPIO17': 'ENC_A', 'GPIO27': 'ENC_B', 'GPIO18': 'I2S_BCLK', 'GPIO19': 'I2S_LRCLK', 'GPIO21': 'I2S_DOUT', 'GPIO22': 'OLED_RES', 'GPIO25': 'OLED_DC', 'GPIO8': 'OLED_CS', 'GPIO10': 'OLED_MOSI', 'GPIO11': 'OLED_CLK',
        'GPIO23': 'BTN_SENSE', 'GPIO24': 'LATCH', 'GPIO5': 'GPIO5', 'GPIO6': 'GPIO6', 'GPIO12': 'GPIO12', 'GPIO13': 'GPIO13', '3V3': '+3V3', '5V': '+5V', 'GND': 'GND'}

# ---------------------------------------------------------------- symbols: pins as (number, name, electrical type, side)
def modsym(k, driven=()):
    p = MOD[k]['pins']; h = (len(p) + 1) // 2 if len(p) > 6 else len(p)
    if k == 'DAC': h = 8
    return dict(kind='ic', pins=[(str(i + 1), n[0], 'passive', 'L' if i < h else 'R') for i, n in enumerate(p)])
SYMS = {'R': dict(kind='R'), 'D': dict(kind='D'), 'C': dict(kind='C'), 'CP': dict(kind='CP'),
        'AMP': dict(kind='ic', pins=[(n, m, 'passive', c) for n, m, c in (('2', 'A-', 'L'), ('3', 'A+', 'L'), ('6', 'B-', 'L'), ('5', 'B+', 'L'), ('1', 'AOUT', 'R'), ('7', 'BOUT', 'R'), ('8', 'V+', 'R'), ('4', 'V-', 'R'))]),
        'PI': dict(kind='ic', pins=[(str(n), PI[n], {'5V': 'power_out', '3V3': 'power_out', 'GND': 'power_in'}.get(PI[n], 'bidirectional') if n not in (4, 17) else 'passive', 'L' if n % 2 else 'R') for n in list(range(1, 40, 2)) + list(range(2, 41, 2))]),
        'ENC': dict(kind='ic', pins=[('A', 'A', 'passive', 'L'), ('C', 'C', 'passive', 'L'), ('B', 'B', 'passive', 'L'), ('S1', 'S1', 'passive', 'R'), ('S2', 'S2', 'passive', 'R'), ('MP', 'CASE', 'passive', 'R')]),
        'OLED': dict(kind='ic', pins=[('1', 'PIN1', 'passive', 'L'), ('2', 'PIN2', 'passive', 'L'), ('3', 'CLK', 'passive', 'L'), ('4', 'MOSI', 'passive', 'L'), ('5', 'RES', 'passive', 'L'), ('6', 'DC', 'passive', 'L'), ('7', 'CS', 'passive', 'L')]),
        'BATT': dict(kind='ic', pins=[('1', 'BAT+', 'passive', 'L'), ('2', 'BAT-', 'passive', 'L')]),
        'JACK': dict(kind='ic', pins=[('S', 'SLEEVE', 'passive', 'L'), ('T', 'TIP', 'passive', 'L'), ('R', 'RING', 'passive', 'L')]),
        'EXP': dict(kind='ic', pins=[(str(i + 1), n, 'passive', 'L') for i, n in enumerate(('3V3', 'GND', 'SDA', 'SCL', 'GPIO5', 'GPIO6', 'GPIO12', 'GPIO13'))]),
        'JP': dict(kind='ic', pins=[('1', 'A', 'passive', 'L'), ('2', 'MID', 'passive', 'L'), ('3', 'B', 'passive', 'L')])}
for k in MOD: SYMS[k] = modsym(k)
def pin_names(sym): return {p[0]: p[1] for p in SYMS[sym]['pins']}

# ---------------------------------------------------------------- parts, with position (centre) and rotation
PARTS = []
def part(ref, sym, fp, value, pins, group, at, rot=0, desc='', side='F'):
    PARTS.append(dict(ref=ref, sym=sym, value=value, pins=pins, fp='%s:%s' % (NAME, fp), group=group, at=at, rot=rot, desc=desc or value, side=side))
def module(ref, k, at, rot, by_name, group, side='F'):
    names = pin_names(k); assert set(by_name) <= set(names.values()), by_name
    part(ref, k, 'MOD_' + k, MOD[k]['part'], {num: by_name.get(n) for num, n in names.items()}, group, at, rot, MOD[k]['title'], side)
GND = 'GND'
part('J1', 'PI', 'PI_ZERO_HEADER', 'Raspberry Pi Zero 2 W', {str(n): GPIO.get(PI[n]) for n in PI}, 'Raspberry Pi Zero 2 W, behind the board', (62.5, 28.5), 180)
module('U1', 'DAC', (56.44, 15.36), 180, {'VIN': '+5V', 'GND': GND, 'DIN': 'I2S_DOUT', 'WSEL': 'I2S_LRCLK', 'BCK': 'I2S_BCLK', 'OL': 'LINE_L', 'OR': 'LINE_R'}, 'DAC, line level only')
g = 'Headphone amplifier: gain 0.3, runs from 5 V, half supply on VREF'
part('U4', 'AMP', 'DIP8', 'NJM4556AD', {'2': 'SUM_L', '3': 'VREF', '6': 'SUM_R', '5': 'VREF', '1': 'OUT_L', '7': 'OUT_R', '8': '+5V', '4': GND}, g, (15.6, 28.5), 0, 'headphone amplifier, DIP-8')
R = lambda ref, val, a, b, at, rot, g: part(ref, 'R', 'R_7.62mm', val, {'1': a, '2': b}, g, at, rot)
C = lambda ref, a, b, at, rot, g, fp='C_1U', desc='': part(ref, 'C', fp, '1uF', {'1': a, '2': b}, g, at, rot, desc)
E = lambda ref, a, b, at, rot, g: part(ref, 'CP', 'CP_220U', '220uF', {'1': a, '2': b}, g, at, rot, '220 uF 6.3 V, 7 mm tall')
C('C1', 'LINE_L', 'IN_L', (37.3, 11.5), 90, g); C('C2', 'LINE_R', 'IN_R', (37.3, 19.5), 90, g)
R('R4', '33k', 'IN_L', 'SUM_L', (31.5, 19.0), 90, g); R('R5', '33k', 'IN_R', 'SUM_R', (34.1, 19.0), 90, g)
R('R9', '10k', 'SUM_L', 'OUT_L', (5.5, 29.4), 0, g); R('R8', '10k', 'SUM_R', 'OUT_R', (5.5, 26.7), 0, g)
R('R6', '10k', '+5V', 'VREF', (5.5, 18.6), 0, g); R('R7', '10k', 'VREF', GND, (5.5, 15.9), 0, g)
R('R10', '10k', 'HP_L', GND, (5.5, 24.0), 0, g); R('R11', '10k', 'HP_R', GND, (5.5, 21.3), 0, g)
E('C3', 'OUT_L', 'HP_L', (17.0, 39.5), 180, g); E('C4', 'OUT_R', 'HP_R', (17.0, 46.6), 180, g); E('C5', 'VREF', GND, (24.0, 39.5), 0, g); E('C6', '+5V', GND, (24.0, 46.6), 0, g)
C('C7', '+5V', GND, (22.3, 28.5), 90, g, desc='1 uF, bent flat')
part('J2', 'JACK', 'JACK_SJ1_3523N', 'SJ1-3523N 3.5 mm jack', {'S': GND, 'T': 'HP_L', 'R': 'HP_R'}, 'Headphone jack, left side', (4.5, JACK_Y), -90)
part('BT1', 'BATT', 'BATT_WIRES', 'Li-po 3.7 V, protected', {'1': 'VBAT', '2': GND}, 'Battery wires', (33.0, 3.5))
part('J3', 'EXP', 'SPARE_8P', 'spare pins', dict(zip('12345678', ('+3V3', GND, 'SDA', 'SCL', 'GPIO5', 'GPIO6', 'GPIO12', 'GPIO13'))), 'Spare Pi pins for later, leave empty', (51.0, 2.2), 0)
module('U2', 'CHG', (19.425, 42.66), -90, {'G': GND, 'BAT': 'VBAT'}, 'USB-C charger, on the back', 'B')
module('U3', 'BST', (19.81, 17.785), -90, {'VIN': 'VBAT', 'G': GND, '5V': '+5V', 'EN': 'BOOST_EN'}, 'Battery to 5 V, on the back', 'B')
g = 'Hold the encoder = on; GPIO24 keeps it on'
part('SW1', 'ENC', 'ENCODER_EC11', 'EC11 encoder, switch, 15 mm shaft', {'A': 'ENC_A', 'C': GND, 'B': 'ENC_B', 'S1': 'VBAT', 'S2': 'BTN', 'MP': GND}, g, (80.5, 18.5))
part('D2', 'D', 'D_DO35', '1N4148', {'1': 'BOOST_EN', '2': 'BTN'}, g, (79.0, 9.2), 0)
part('D3', 'D', 'D_DO35', '1N4148', {'1': 'BOOST_EN', '2': 'LATCH'}, g, (79.0, 5.7), 0)
R('R1', '4.7k', 'BOOST_EN', GND, (79.0, 2.2), 0, g)
R('R2', '10k', 'BTN', 'BTN_SENSE', (90.9, 18.0), 90, g); R('R3', '33k', GND, 'BTN_SENSE', (93.5, 18.0), 90, g)
g = 'Display (SPI), and two solder blobs for its power pin order'
part('DS1', 'OLED', 'OLED_7P', '1.3in OLED SH1106 SPI, Inland KS0056', {'1': 'OLED_1', '2': 'OLED_2', '3': 'OLED_CLK', '4': 'OLED_MOSI', '5': 'OLED_RES', '6': 'OLED_DC', '7': 'OLED_CS'}, g, (18.0, 3.3), 180)      # upside down: its joints must not end under the charger
part('JP1', 'JP', 'JUMPER3', 'pin 1: A = GND, B = 3V3', {'1': GND, '2': 'OLED_1', '3': '+3V3'}, g, (32.2, 30.4))
part('JP2', 'JP', 'JUMPER3', 'pin 2: A = 3V3, B = GND', {'1': '+3V3', '2': 'OLED_2', '3': GND}, g, (32.2, 27.4))
PWR = ('+5V', 'VBAT'); AUDIO = ('HP_L', 'HP_R', 'OUT_L', 'OUT_R')
def nets():
    n = {}
    for p in PARTS:
        for pin, net in p['pins'].items():
            if net: n.setdefault(net, []).append((p['ref'], pin))
    return n
