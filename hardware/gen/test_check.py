"""Plants one fault per copy of the finished board and makes sure check.py notices. KiCad's Python."""
import os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pcblib import *
T = os.path.join(os.environ['S'], 'faults'); os.makedirs(T, exist_ok=True)
def swap(b, r, x, y): p = {q.GetNumber(): q for q in b.b.FindFootprintByReference(r).Pads()}; n = p[x].GetNet(); p[x].SetNet(p[y].GetNet()); p[y].SetNet(n)
def names(b, r, *nets): return [next(p.GetNumber() for p in b.b.FindFootprintByReference(r).Pads() if p.GetNetname().lstrip('/') == n) for n in nets]
def turn(b, r): f = b.b.FindFootprintByReference(r); f.SetOrientationDegrees(f.GetOrientationDegrees() + 180)
def thin(b):
    for t in b.b.GetTracks():
        if t.GetClass() != 'PCB_VIA' and t.GetNetname().lstrip('/') == 'VBAT': t.SetWidth(mm(.3))
def small(b):
    for p in b.b.FindFootprintByReference('BT1').Pads(): p.SetSize(pcbnew.VECTOR2I(mm(3), mm(3.4)))
def slots(b):
    for p in b.b.FindFootprintByReference('J2').Pads():
        if p.GetNumber() == 'S': p.SetDrillSize(pcbnew.VECTOR2I(mm(1.5), mm(.8)))
def print_(b): [t.SetTextThickness(mm(.12)) for t in b.b.GetDrawings() if t.GetClass() == 'PCB_TEXT']
def value(b, r, v): b.b.FindFootprintByReference(r).SetValue(v)
FAULTS = {'none': lambda b: None, 'battery reversed': lambda b: swap(b, 'BT1', '1', '2'), 'D2 reversed': lambda b: swap(b, 'D2', '1', '2'), 'charger reversed (BAT and G swapped)': lambda b: swap(b, 'U2', *names(b, 'U2', 'VBAT', 'GND')), 'boost reversed (5V and battery swapped)': lambda b: swap(b, 'U3', *names(b, 'U3', '+5V', 'VBAT')), 'DAC turned round': lambda b: turn(b, 'U1'), 'amplifier turned round': lambda b: turn(b, 'U4'), 'C3 reversed': lambda b: swap(b, 'C3', '1', '2'),
          'BCLK and LRCLK swapped': lambda b: swap(b, 'U1', *names(b, 'U1', 'I2S_BCLK', 'I2S_LRCLK')), 'display CS and DC swapped': lambda b: swap(b, 'DS1', *names(b, 'DS1', 'OLED_CS', 'OLED_DC')), 'R4 33k became 10k': lambda b: value(b, 'R4', '10k'),
          'module moved 0.2 mm': lambda b: b.b.FindFootprintByReference('U2').Move(pcbnew.VECTOR2I(mm(.2), 0)), 'Pi pins 1 and 2 swapped': lambda b: swap(b, 'J1', '1', '2'), 'thin battery tracks': thin, 'small battery pads': small, 'short jack slots': slots, 'thin printing': print_,  'left and right swapped': lambda b: swap(b, 'J2', 'T', 'R'), 'jack moved 0.3 mm': lambda b: b.b.FindFootprintByReference('J2').Move(pcbnew.VECTOR2I(mm(.3), 0)), 'charger on the front': lambda b: b.b.FindFootprintByReference('U2').Flip(b.b.FindFootprintByReference('U2').GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT), 'R2 back to 22k': lambda b: value(b, 'R2', '22k'), 'display 3V3 on wrong side': lambda b: swap(b, 'JP1', '1', '3')}
files = {}
for i, (n, f) in enumerate(FAULTS.items()): b = Brd(pcbnew.LoadBoard(BOARD_FILE)); f(b); files[n] = '%s/f%d.kicad_pcb' % (T, i); pcbnew.SaveBoard(files[n], b.b)
run = lambda n: subprocess.run([sys.executable, 'check.py'], env=dict(os.environ, SHUFFY_BOARD=files[n]), capture_output=True, text=True)
with ThreadPoolExecutor(3) as ex: res = dict(zip(files, ex.map(run, files)))
ok = True
for n, r in res.items():
    good = (r.returncode == 0) == (n == 'none') and 'rules hold' in r.stdout; ok &= good; print('ok  ' if good else 'BAD ', n, '->', r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-200:])
sys.exit(not ok)
