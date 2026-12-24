#!/usr/bin/env python3
"""Checks the finished board against docs/DESIGN.md and the module makers' own board files. Run with KiCad's Python. Exit 0 only if every rule holds.
The tables here are typed from DESIGN.md and maker_pins.json is extracted from the makers' files: on purpose neither comes from design.py."""
import json, os, sys
from math import hypot
import pcbnew
HERE = os.path.dirname(os.path.abspath(__file__)); mm = pcbnew.ToMM; bad = []; n_ok = 0
def rule(ok, text, detail=''):
    global n_ok
    if ok: n_ok += 1
    else: bad.append(text); print('FAIL ', text, detail)
b = pcbnew.LoadBoard(os.environ.get('SHUFFY_BOARD') or os.path.join(HERE, '..', 'shuffy.kicad_pcb')); OX, OY = 60.0, 140.0
W = lambda v: (mm(v.x) - OX, OY - mm(v.y)); F = {f.GetReference(): f for f in b.GetFootprints()}; net = lambda p: p.GetNetname().lstrip('/')
def at(x, y):
    h = [(r, p) for r, f in F.items() for p in f.Pads() if hypot(W(p.GetPosition())[0] - x, W(p.GetPosition())[1] - y) < .03]; return h[0][1] if len(h) == 1 else None
def expect(x, y, want, what, drill):
    p = at(x, y); rule(p is not None, '%s: one hole at (%.2f, %.2f)' % (what, x, y))
    if p is None: return
    got = net(p); rule(got == want or (want is None and got.startswith('unconnected')), '%s is %s' % (what, want), got); rule(mm(p.GetDrillSize().x) >= drill - .001, '%s drill' % what, mm(p.GetDrillSize().x))
# 1. modules: maker's hole positions, turned and moved as DESIGN.md says -> (net wanted per maker's signal name)
M = json.load(open(os.path.join(HERE, 'maker_pins.json')))
PLACE = {'U1': (41.2, 5.2, 'half turn'), 'U2': (9.9, 31.23, 'on the back, USB-C up'), 'U3': (10.92, 12.07, 'on the back, USB-C up')}      # lower left corner, seen from the front
WANT = {'U1': {'VIN': '+5V', 'AGND': 'GND', 'DATA_IN': 'I2S_DOUT', 'WORDSEL_IN': 'I2S_LRCLK', 'BITCLK_IN': 'I2S_BCLK', 'OUTL': 'LINE_L', 'OUTR': 'LINE_R'},
        'U2': {'GND': 'GND', 'VBAT': 'VBAT'}, 'U3': {'GND': 'GND', 'VIN': 'VBAT', 'VDD': '+5V', 'EN': 'BOOST_EN'}}
LEFT_OUT = {('U2', '5V'), ('U2', 'D-'), ('U2', 'D+')}      # would end under the headphone jack: no hole on purpose
rule(set(M) == set(PLACE), 'three modules')
for ref, m in M.items():
    x0, y0, how = PLACE[ref]; w, h = m['w'], m['h']; spot = {'half turn': lambda x, y: (w - x, h - y), 'on the back, USB-C up': lambda x, y: (h - y, w - x)}[how]; rule(set(WANT[ref]) <= {p[0] for p in m['pins']}, ref + ' signal names exist')
    for s, x, y, d in m['pins']:
        px, py = spot(x, y)
        if (ref, s) in LEFT_OUT: rule(at(x0 + px, y0 + py) is None, '%s %s has no hole' % (ref, s))
        else: expect(x0 + px, y0 + py, WANT[ref].get(s), '%s %s' % (ref, s), .95)
# 2. Pi header: official pin numbering, seen from the front with the USB ports up: pin 1 upper right, at the SD-card end
PI = {1: '+3V3', 17: '+3V3', 2: '+5V', 4: '+5V', 3: 'SDA', 5: 'SCL', 11: 'ENC_A', 13: 'ENC_B', 12: 'I2S_BCLK', 35: 'I2S_LRCLK', 40: 'I2S_DOUT', 15: 'OLED_RES', 19: 'OLED_MOSI', 22: 'OLED_DC', 23: 'OLED_CLK', 24: 'OLED_CS', 16: 'BTN_SENSE', 18: 'LATCH', 29: 'GPIO5', 31: 'GPIO6', 32: 'GPIO12', 33: 'GPIO13'}
PI.update({n: 'GND' for n in (6, 9, 14, 20, 25, 30, 34, 39)})
for n in range(1, 41): expect(86.63 - 2.54 * ((n - 1) // 2), 29.77 if n % 2 else 27.23, PI.get(n), 'Pi pin %d' % n, 1.0)
for i, s in enumerate(('OLED_1', 'OLED_2', 'OLED_CLK', 'OLED_MOSI', 'OLED_RES', 'OLED_DC', 'OLED_CS')): expect(25.62 - 2.54 * i, 3.3, s, 'display pin %d' % (i + 1), 1.0)
for i, s in enumerate(('+3V3', 'GND', 'SDA', 'SCL', 'GPIO5', 'GPIO6', 'GPIO12', 'GPIO13')): expect(42.11 + 2.54 * i, 2.2, s, 'spare pin %d' % (i + 1), 1.0)
# headphone amplifier, NJM4556A data sheet: 1 out A, 2 in- A, 3 in+ A, 4 V-, 5 in+ B, 6 in- B, 7 out B, 8 V+; notch to the right, so pin 1 is upper right
for n, x, y, s in ((1, 19.41, 32.31, 'OUT_L'), (2, 16.87, 32.31, 'SUM_L'), (3, 14.33, 32.31, 'VREF'), (4, 11.79, 32.31, 'GND'), (5, 11.79, 24.69, 'VREF'), (6, 14.33, 24.69, 'SUM_R'), (7, 16.87, 24.69, 'OUT_R'), (8, 19.41, 24.69, '+5V')): expect(x, y, s, 'amplifier pin %d' % n, .8); rule(at(x, y) is not None and at(x, y).GetNumber() == str(n), 'amplifier pin %d number' % n)
# headphone jack, from the maker's drawing with the nose to the left: sleeve 4.5 behind the board edge, ring above, tip below, 5 pegs. Tip = left
for s, x, y, k in (('GND', 4.5, 48.0, 'sleeve'), ('HP_R', 9.5, 53.0, 'ring'), ('HP_L', 9.5, 43.0, 'tip')):
    expect(x, y, s, 'jack ' + k, .8); q = at(x, y); rule(q is not None and sorted((round(mm(q.GetDrillSize().x), 2), round(mm(q.GetDrillSize().y), 2))) == [.8, 1.6], 'jack %s slot 0.8 x 1.6' % k)
for x, y in ((2, 43), (4.5, 43), (2, 53), (4.5, 53), (9.5, 48)): q = at(x, y); rule(q is not None and abs(mm(q.GetDrillSize().x) - 1.2) < .01 and not q.GetNumber(), 'jack peg hole at %s, %s' % (x, y))
# 3. small parts by value and nets
def pads(r): return {p.GetNumber(): net(p) for p in F[r].Pads()}
for r, v, a, c in (('R4', '33k', 'IN_L', 'SUM_L'), ('R5', '33k', 'IN_R', 'SUM_R'), ('R9', '10k', 'SUM_L', 'OUT_L'), ('R8', '10k', 'SUM_R', 'OUT_R'), ('R6', '10k', '+5V', 'VREF'), ('R7', '10k', 'VREF', 'GND'), ('R10', '10k', 'HP_L', 'GND'), ('R11', '10k', 'HP_R', 'GND'),
                   ('C1', '1uF', 'LINE_L', 'IN_L'), ('C2', '1uF', 'LINE_R', 'IN_R'), ('C7', '1uF', '+5V', 'GND'), ('R1', '4.7k', 'BOOST_EN', 'GND'), ('R2', '10k', 'BTN', 'BTN_SENSE'), ('R3', '33k', 'GND', 'BTN_SENSE')): rule(F[r].GetValue() == v and {a, c} == set(pads(r).values()), '%s %s between %s and %s' % (r, v, a, c), pads(r))
for r, v, k, a in (('D2', '1N4148', 'BOOST_EN', 'BTN'), ('D3', '1N4148', 'BOOST_EN', 'LATCH')): rule(F[r].GetValue() == v and pads(r) == {'1': k, '2': a}, '%s band at %s' % (r, k), pads(r))
for r, a, c in (('C3', 'OUT_L', 'HP_L'), ('C4', 'OUT_R', 'HP_R'), ('C5', 'VREF', 'GND'), ('C6', '+5V', 'GND')): rule(F[r].GetValue() == '220uF' and pads(r) == {'1': a, '2': c}, '%s plus at %s' % (r, a), pads(r))
rule(pads('SW1') == {'A': 'ENC_A', 'B': 'ENC_B', 'C': 'GND', 'S1': 'VBAT', 'S2': 'BTN', 'MP': 'GND'}, 'encoder', pads('SW1')); rule(pads('BT1') == {'1': 'VBAT', '2': 'GND'}, 'battery', pads('BT1'))
rule(pads('JP1') == {'1': 'GND', '2': 'OLED_1', '3': '+3V3'} and pads('JP2') == {'1': '+3V3', '2': 'OLED_2', '3': 'GND'}, 'jumpers: A = GND first, B = VCC first')
NETS = set(PI.values()) | {'LINE_L', 'LINE_R', 'IN_L', 'IN_R', 'SUM_L', 'SUM_R', 'OUT_L', 'OUT_R', 'VREF', 'HP_L', 'HP_R', 'VBAT', 'BTN', 'BOOST_EN', 'OLED_1', 'OLED_2', ''}
rule({str(n).lstrip('/') for n in b.GetNetsByName() if 'unconnected' not in str(n)} == NETS, 'no other nets', {str(n) for n in b.GetNetsByName()} ^ NETS)
# 4. shape, copper, hand soldering
poly = pcbnew.SHAPE_POLY_SET(); ok = b.GetBoardPolygonOutlines(poly, False); bb = poly.BBox(); e = (mm(bb.GetLeft()) - OX, OY - mm(bb.GetBottom()), mm(bb.GetRight()) - OX, OY - mm(bb.GetTop()))
rule(ok and max(abs(i - j) for i, j in zip(e, (0, 0, 95, 55))) < .06, 'outline', e); rule(b.GetCopperLayerCount() == 2 and abs(mm(b.GetDesignSettings().GetBoardThickness()) - 1.6) < .001, '2 layers, 1.6 mm')
inside = lambda x, y: poly.Contains(pcbnew.VECTOR2I(pcbnew.FromMM(OX + x), pcbnew.FromMM(OY - y)))
for x, y, want in ((28.5, 53, 1), (29.5, 53, 0), (28.5, 33, 1), (60, 32.4, 0), (60, 31.8, 1), (94.5, 32.4, 0), (94.6, 28, 1), (.6, 48, 0), (1.6, 48, 1), (.6, 45, 1), (.6, 51, 1), (31.5, 33.5, 0)): rule(inside(x, y) == bool(want), 'board %s (%s, %s)' % ('covers' if want else 'leaves free', x, y))
for x, y in ((26.41, 51.55), (26.41, 33.77)): p = at(x, y); rule(p is not None and abs(mm(p.GetDrillSize().x) - 2.6) < .01 and not p.GetNumber(), 'charger seat hole at %s, %s' % (x, y))
allp = [(r, p) for r, f in F.items() for p in f.Pads() if p.GetNumber()]
for r, p in allp:
    s = p.GetSize(pcbnew.F_Cu); d = p.GetDrillSize(); what = '%s pad %s' % (r, p.GetNumber())
    rule(p.HasHole() or r.startswith('JP'), what + ' is through-hole')
    if p.HasHole(): rule(min(mm(s.x - d.x), mm(s.y - d.y)) >= .69, what + ' has at least 0.35 mm ring', (mm(s.x), mm(d.x)))
rule([r for r, f in F.items() if f.IsFlipped()] == ['U2', 'U3'] or sorted(r for r, f in F.items() if f.IsFlipped()) == ['U2', 'U3'], 'only the charger and the boost board are on the back')
# every joint can be reached when its turn comes (order: small parts, DAC, jack, knob, charger and boost, Pi, display): who may have joints or pins inside whose body
BODY = {'U1': (41.2, 5.2, 71.68, 25.52), 'U2': (9.9, 30.1, 28.95, 54.09), 'U3': (10.92, 12.07, 28.7, 23.5), 'SW1': (74.4, 12.6, 86.6, 24.4), 'J2': (1.2, 42, 12.2, 54), 'J1': (30, 25, 95, 55)}
for o, (x0, y0, x1, y1) in BODY.items():
    under = {r for r, p in allp if r != o and p.HasHole() and x0 < W(p.GetPosition())[0] < x1 and y0 < W(p.GetPosition())[1] < y1}; rule(under == ({'C3', 'C4', 'C5', 'C6', 'U4', 'C7'} if o == 'U2' else set()), 'pins under %s' % o, under)
rule(all(W(p.GetPosition())[1] < 12.07 - 2 and W(p.GetPosition())[1] < 25 - 2 for p in F['DS1'].Pads()), 'display joints clear of the boost board and the Pi (they are soldered last, from behind)')
# 0.7 mm carries 1.5 A with little heating; the router narrows 1.0 mm tracks between pads
MIN = {'+5V': .7, 'VBAT': .7}; tr = [t for t in b.GetTracks()]
for n, w in MIN.items(): t = [mm(x.GetWidth()) for x in tr if x.GetClass() != 'PCB_VIA' and net(x) == n]; rule(t and min(t) >= w, '%s tracks at least 0.7 mm wide' % n, sorted(set(t)))
rule(not [t for t in tr if t.GetClass() == 'PCB_VIA' and net(t) == 'VBAT'], 'no vias in the battery tracks')
for n in ('HP_L', 'HP_R', 'OUT_L', 'OUT_R'): t = [mm(x.GetWidth()) for x in tr if x.GetClass() != 'PCB_VIA' and net(x) == n]; rule(t and min(t) >= .3, '%s tracks at least 0.3 mm wide' % n, sorted(set(t)))
vip = [(r, p.GetNumber()) for t in tr if t.GetClass() == 'PCB_VIA' for r, p in allp if p.GetEffectiveShape(pcbnew.F_Cu).Collide(pcbnew.SHAPE_CIRCLE(t.GetPosition(), 1), pcbnew.FromMM(.4))]; rule(not vip, 'no vias in or touching pads', vip)
# battery pads: big, side by side on the bottom edge, plus on the left; and clear of the battery itself (its pocket starts at Y 8.2)
for n, x in (('1', 30.0), ('2', 36.0)):
    p = at(x, 3.5); rule(p is not None and p.GetNumber() == n, 'battery pad %s at (%.1f, 3.5)' % (n, x))
    if p: s, q = p.GetSize(pcbnew.F_Cu), p.GetBoundingBox(); rule(mm(s.x) >= 4.59 and mm(s.y) >= 5.99, 'battery pad %s at least 4.6 x 6.0' % n, (mm(s.x), mm(s.y))); rule(OY - mm(q.GetTop()) < 8.2 and mm(p.GetDrillSize().x) >= 1.5, 'battery pad %s clear of the battery, hole 1.5' % n)
# factory limits (JLCPCB's published ones, read 2026-12-22): slots twice as long as wide, holes 0.45 apart, ring 0.25, printed lines 0.15, text 1.0 high
holes = [(r, p, mm(p.GetDrillSize().x), mm(p.GetDrillSize().y)) for r, f in F.items() for p in f.Pads() if p.HasHole()]
for r, p, dx, dy in holes: rule(dx == dy or max(dx, dy) >= 2 * min(dx, dy) - .001, '%s pad %s slot at least twice as long as wide' % (r, p.GetNumber()), (dx, dy))
hs = [(p.GetEffectiveHoleShape(), '%s.%s' % (r, p.GetNumber())) for r, p, _, _ in holes] + [(t.GetEffectiveHoleShape(), 'via') for t in tr if t.GetClass() == 'PCB_VIA']
near = [(a[1], c[1]) for i, a in enumerate(hs) for c in hs[i + 1:] if a[0].Collide(c[0], pcbnew.FromMM(.45))]; rule(not near, 'holes at least 0.45 mm apart', near)
for f in F.values():
    for g in f.GraphicalItems():
        if g.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS) and g.GetClass() == 'PCB_SHAPE': rule(mm(g.GetWidth()) >= .149, 'printed line of %s at least 0.15' % f.GetReference(), mm(g.GetWidth()))
# 5. printed text never on a pad
txt = [t for t in b.GetDrawings() if t.GetClass() == 'PCB_TEXT'] + [t for f in F.values() for t in f.GraphicalItems() if t.GetClass() == 'PCB_TEXT']
for t in txt:
    if t.GetLayer() not in (pcbnew.F_SilkS, pcbnew.B_SilkS): continue
    rule(mm(t.GetTextHeight()) >= .999 and mm(t.GetTextThickness()) >= .149, 'text "%s" printable' % t.GetShownText(False), (mm(t.GetTextHeight()), mm(t.GetTextThickness())))
    L = pcbnew.F_Cu if t.GetLayer() == pcbnew.F_SilkS else pcbnew.B_Cu; hit = [(r, p.GetNumber()) for r, p in allp if p.IsOnLayer(L) and t.GetEffectiveTextShape().Collide(p.GetEffectiveShape(L), pcbnew.FromMM(.14))]
    rule(not hit, 'text "%s" clear of pads' % t.GetShownText(False), hit); rule(poly.Contains(t.GetBoundingBox().GetCenter()), 'text "%s" on the board' % t.GetShownText(False))
shown = [t for t in txt if t.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS) and t.IsVisible()]
for i, a in enumerate(shown):
    for c in shown[i + 1:]:
        if a.GetLayer() == c.GetLayer(): rule(not a.GetEffectiveTextShape().Collide(c.GetEffectiveTextShape(), pcbnew.FromMM(.1)), 'text "%s" and "%s" apart' % (a.GetShownText(False), c.GetShownText(False)))
print('%d rules hold, %d broken' % (n_ok, len(bad))); sys.exit(bool(bad))
