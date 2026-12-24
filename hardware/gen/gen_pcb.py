# -*- coding: utf-8 -*-
"""Place the parts, draw outline and names: shuffy.kicad_pcb, not routed yet (route.sh does that). KiCad's Python."""
from pcblib import *
from outline import outline
def main():
    pcbnew.KIID.SeedGenerator(int(os.environ.get('SHUFFY_SEED', '11')))
    if os.path.exists(BOARD_FILE): os.remove(BOARD_FILE)
    b = pcbnew.NewBoard(BOARD_FILE); b.SetCopperLayerCount(2); b.GetDesignSettings().SetBoardThickness(mm(D.BOARD_T)); B = Brd(b)
    comps, nets = read_netlist(); outline(B); pos = {p['ref']: (p['at'], p['rot'], p['side']) for p in D.PARTS}
    for ref, c in comps.items():
        (x, y), rot, side = pos[ref]
        fp = B.add_fp(ref, c['footprint'].split(':')[1], x, y, rot, side, c['value'], c['fields'])
        fp.SetPath(pcbnew.KIID_PATH(c['sheet_tstamps'] + c['tstamp'])); fp.Reference().SetVisible(False); fp.Value().SetVisible(False)
    for i, (x, y) in enumerate(D.PEGS):
        fp = B.add_fp('H%d' % (i + 1), 'PEG', x, y); fp.Reference().SetVisible(False); fp.Value().SetVisible(False); fp.SetAttributes(pcbnew.FP_EXCLUDE_FROM_BOM | pcbnew.FP_EXCLUDE_FROM_POS_FILES | pcbnew.FP_BOARD_ONLY)
    for name, nodes in nets.items():
        for ref, num in nodes:
            for p in B.fps[ref].Pads():
                if p.GetNumber() == num: p.SetNet(B.net(name))
    F, K = pcbnew.F_SilkS, pcbnew.B_SilkS
    for p in D.PARTS:
        if p['ref'] in ('D2', 'D3'): B.text(p['ref'], p['at'][0] + 6.4, p['at'][1], F, 1.0, .16); B.text('4148', p['at'][0] + .5, p['at'][1], F, .8, .13)
        elif p['sym'] in ('R', 'D'): B.text('%s %s' % (p['ref'], p['value']), p['at'][0], p['at'][1], F, .8, .12, p['rot'])
        elif p['sym'] == 'C': B.text(p['ref'], p['at'][0], p['at'][1], F, .9, .15, 90)
        elif p['sym'] == 'CP': B.text(p['ref'], p['at'][0], p['at'][1] - 1.9, F, .9, .15)
    (bx, by) = pos['BT1'][0]
    for s, d in (('BAT+', -3), ('BAT-', 3)): B.text(s, bx + d, by + 3.8, F, .9, .15); B.text(s, bx + d, by + 3.8, K, .9, .15, 0, True)
    for p in B.fps['BT1'].Pads(): p.SetLocalThermalSpokeWidthOverride(mm(1.2))      # the full battery current goes through these
    for i, s in enumerate(('1', '2', 'CLK', 'MOSI', 'RES', 'DC', 'CS')): B.text(s, 25.62 - 2.54 * i, 6.4, K, .7, .15, 90, True)
    for i, s in enumerate(('3V3', 'GND', 'SDA', 'SCL', '5', '6', '12', '13')): B.text(s, 42.11 + 2.54 * i, 4.0, F, .6, .15)
    for r in ('JP1', 'JP2'):
        x, y = pos[r][0]; B.text('A', x - 3.1, y, F, 1.0, .16); B.text('B', x + 3.1, y, F, 1.0, .16)
    B.text('shuffy', 80.5, 18.4, K, 2.4, .36, 0, True); B.text('rev %s' % D.REV, 80.5, 15.6, K, .9, .14, 0, True)
    for i, t in enumerate(('DISPLAY PINS', 'GND first: join both A', 'VCC first: join both B')): B.text(t, 56.0, 17.8 - 1.7 * i, K, .9, .14, 0, True)
    B.text('Pi goes on this side', 56.0, 13.0, K, 1.0, .16, 0, True)
    for i, t in enumerate(('POWER ONLY THROUGH THE', "USB-C PORT, NOT THE PI'S")): B.text(t, 14.5, 11.6 - 1.9 * i, F, .85, .15)
    b.GetTitleBlock().SetTitle('shuffy'); b.GetTitleBlock().SetRevision(D.REV); b.GetTitleBlock().SetDate(D.DATE)
    pcbnew.SaveBoard(BOARD_FILE, b); print('placed', len(comps), 'parts')
if __name__ == '__main__': main()
