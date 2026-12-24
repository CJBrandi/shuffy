# -*- coding: utf-8 -*-
"""Import the routed session, pour GND on both sides (GND also has its own tracks), save. Usage: finish.py file.ses"""
from pcblib import *
from outline import corners
b = pcbnew.LoadBoard(BOARD_FILE)
if not pcbnew.ImportSpecctraSES(b, sys.argv[1]): raise SystemExit('session import failed')
for t in b.GetTracks():
    if t.GetClass() != 'PCB_VIA' and t.GetWidth() < mm(.2): t.SetWidth(mm(.2))      # the router narrows a few short pieces; DRC judges the result
B = Brd(b); full = [(x, y) for x, y, r in corners(.4)]
for L in 'FB': B.zone('GND', L, full, 'GND_' + L, clearance=.25, minw=.25, solid=False)
for z in b.Zones():
    if not z.GetIsRuleArea(): z.SetThermalReliefGap(mm(.35)); z.SetThermalReliefSpokeWidth(mm(.6))      # easy to solder by hand
pcbnew.ZONE_FILLER(b).Fill(b.Zones()); pcbnew.SaveBoard(BOARD_FILE, b)
print('tracks', len([t for t in b.GetTracks() if t.GetClass() != 'PCB_VIA']), 'vias', len([t for t in b.GetTracks() if t.GetClass() == 'PCB_VIA']))
