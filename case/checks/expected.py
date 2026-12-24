"""Numbers typed by hand from docs/DESIGN.md (not read from any .scad file), used to check the model
of the electronics and the key features of the case. The lead list is compared with the KiCad board."""
import os, re, subprocess

BT = 5.5            # board front
PCBNEW_PY = '/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3'


def box(x0, x1, y0, y1, z0, z1):
    return 'translate([%g,%g,%g]) cube([%g,%g,%g]);' % (x0, y0, z0, x1 - x0, y1 - y0, z1 - z0)


ALL = box(-30, 130, -30, 90, -30, 60)
AXIS = dict(x0=(0, 0), y0=(0, 1), z0=(0, 2), x1=(1, 0), y1=(1, 1), z1=(1, 2))

# (name, what to measure, probe box, {bound: expected})
MEASURE = [
    ('Pi PCB', 'pi_zero();', box(29, 96, 24, 56, -1, 1.0), dict(x0=30, x1=95, y0=25, y1=55, z0=0)),
    ('header pin ends behind the Pi', 'header_tails();', ALL,
     dict(x0=38.37 - 0.8, x1=86.63 + 0.8, y0=27.23 - 0.8, y1=29.77 + 0.8, z0=-1.6, z1=0)),
    ('header pin tips', 'header_pins();', ALL, dict(z1=9.9)),
    ('micro-USB sockets reach Y 56', 'pi_zero();', box(30, 70, 55.2, 60, -5, 10), dict(x0=37, x1=57.6, y1=56)),
    ('microSD card reaches X 97', 'pi_zero();', box(95.5, 99, 25, 55, -5, 10), dict(x1=97, z0=1.4, z1=2.6)),
    ('board', 'board();', ALL, dict(x0=0, x1=95, y0=0, y1=55, z0=3.9, z1=5.5)),
    ('board top part ends at X 29', 'board();', box(-5, 100, 40, 41, 0, 10), dict(x1=29)),
    ('board right part ends at Y 32.1', 'board();', box(60, 61, -5, 60, 0, 10), dict(y1=32.1)),
    ('jack nose to X -1.8, centre Y 48 Z 8', 'jack();', box(-5, -0.1, 30, 60, 0, 20),
     dict(x0=-1.8, y0=45, y1=51, z0=5, z1=11)),
    ('jack body', 'jack();', box(2, 20, 30, 60, 0, 20), dict(x1=12.2, y0=42, y1=54, z1=BT + 5)),
    ('DAC U1', 'dac();', ALL, dict(x0=39.0, x1=71.68, y0=5.2, y1=25.52, z1=BT + 9.3)),
    ('D2 D3 R1', 'small_parts();', box(70, 86, 0, 11, 0, 20), dict(x0=74, x1=84, y0=1, y1=10.3, z1=BT + 2.4)),
    ('R2 R3', 'small_parts();', box(87, 97, 12, 24, 0, 20), dict(x0=89.6, x1=94.8, y0=13.2, y1=22.8)),
    ('charger U2, behind the board', 'charger();', ALL, dict(x0=9.9, x1=28.95, y0=29.9, y1=55.2, z0=-6.0, z1=3.9)),
    ('boost U3, behind the board', 'boost();', ALL, dict(x0=10.92, x1=28.7, y0=12.07, y1=23.5, z0=-4.8, z1=3.9)),
    ('amplifier U4 stays under the display (Z 10.9)', 'small_parts();', box(12, 19, 26, 30, 0, 20), dict(z1=10.3)),
    ('capacitors C3-C6', 'small_parts();', box(12.5, 29, 36, 52, 0, 20), dict(x0=13.85, x1=27.15, y0=36.35, y1=49.75, z1=BT + 7.5)),
    ('its USB-C', 'charger();', box(0, 40, 54.2, 60, -10, 3), dict(x0=14.95, x1=23.9, y1=55.2, z0=-3.4, z1=-0.2)),
    ('display board', 'display();', box(0, 36, 0, 32, 12.2, 13.2), dict(x0=0.3, x1=35.7, y0=1.8)),
    ('display board height', 'display();', box(30, 31, 3, 4, 0, 20), dict(z0=BT + 6.6, z1=BT + 7.8)),
    ('display glass', 'display();', box(-5, 40, 6, 40, 13.35, 20), dict(x0=0.7, x1=35.3, y0=6.8, y1=29.8, z1=14.8)),
    ('encoder body', 'encoder();', box(60, 100, 0, 40, 0, 12.45), dict(x0=73, x1=88.5, y0=11.7, y1=25.3)),
    ('encoder neck to 11.5 above the board', 'encoder();', box(60, 100, 0, 40, 13, 16.95),
     dict(x0=77, x1=84, y0=15, y1=22)),
    ('encoder shaft top 21.5 above the board (body 6.5 + shaft 15)', 'encoder();', ALL, dict(z1=BT + 21.5)),
    ('battery at its biggest, 63 x 39', 'battery();', ALL, dict(x0=30.85, x1=93.85, y0=8.5, y1=47.5)),
    ('battery thickness', 'translate([0,0,12]) battery();', ALL, dict(z0=0, z1=8.3)),
    # features of the printed parts
    ('post 1 over the Pi', 'front_world();', box(31, 32, 51, 52, -5, 14), dict(z0=1.6)),
    ('post 2 over the Pi', 'front_world();', box(93.4, 94, 51, 52, -5, 14), dict(z0=1.6)),
    ('back post 1 reaches the Pi underside', 'back_world();', box(31, 32, 51, 52, -5, 10), dict(z1=-0.3)),
    ('back post 2 reaches the Pi underside', 'back_world();', box(93.4, 94, 51, 52, -5, 10), dict(z1=-0.3)),
    ('hold-down lower right', 'front_world();', box(91.5, 92, 2.5, 3.5, -5, 14), dict(z0=BT)),
    ('support lower right', 'back_world();', box(91.5, 92, 2.5, 3.5, -5, 10), dict(z1=3.9)),
    ('front hold-down left', 'front_world();', box(3, 4, 38, 39, -5, 14), dict(z0=BT)),
    ('back support left', 'back_world();', box(2.8, 3.6, 38, 39, -5, 10), dict(z1=3.9)),
    ('display spacer 4.0 thick at the pins', 'display_spacer_world();', ALL,
     dict(z0=BT, z1=BT + 4.0, x0=9.1, x1=26.9, y0=2.05, y1=4.55)),
    ('display rest carries the lower end', 'display_rest_world();', ALL, dict(z0=BT, z1=BT + 6.6, y0=33.4, y1=35.2)),
    ('front inside clears the DAC jack', 'front_world();', box(45, 46, 14, 15, 8, 30), dict(z0=15.5)),
]


def check(case):
    """yields (name, [scad bodies], judge(list of triangle lists, bbox) -> (ok, info))"""
    for name, geo, probe, want in MEASURE:
        def judge(res, bbox, want=want):
            if not res[0]:
                return False, 'nothing there'
            b = bbox(res[0])
            got = {k: b[AXIS[k][0]][AXIS[k][1]] for k in want}
            bad = ['%s=%.2f want %.2f' % (k, got[k], want[k]) for k in want if abs(got[k] - want[k]) > 0.06]
            return not bad, '; '.join(bad) if bad else ' '.join('%s=%.2f' % (k, got[k]) for k in want)
        yield 'design: ' + name, ['intersection(){ union(){ %s } %s }' % (geo, probe)], judge

    # display window over the picture area 3.3..32.7 x 8.8..23.5
    body = 'intersection(){ front_world(); %s }' % box(3.3 - 0.4, 32.7 + 0.4, 8.8 - 0.4, 23.5 + 0.4, 8, 30)
    yield 'design: window is open over picture + 0.4', [body], lambda r, bbox: (not r[0], 'clear' if not r[0] else 'covered')


def check_leads(case):
    """compare parts.scad back_pads / front_pads with the drilled pads of the KiCad board"""
    pcb = os.path.join(case, '..', 'hardware', 'shuffy.kicad_pcb')
    code = ('import pcbnew\nb=pcbnew.LoadBoard(%r)\n'
            'for f in b.GetFootprints():\n'
            '    for p in f.Pads():\n'
            '        if p.GetDrillSize().x:\n'
            '            q=p.GetPosition(); s=p.GetBoundingBox()\n'
            '            print("PAD", f.GetReference(), pcbnew.ToMM(q.x)-60, 140-pcbnew.ToMM(q.y), max(pcbnew.ToMM(s.GetWidth()), pcbnew.ToMM(s.GetHeight()))/2, pcbnew.ToMM(s.GetWidth())/2, pcbnew.ToMM(s.GetHeight())/2)\n') % os.path.abspath(pcb)
    if not (os.path.exists(pcb) and os.path.exists(PCBNEW_PY)):
        return False, 'board file or KiCad python not found'
    out = subprocess.run([PCBNEW_PY, '-B', '-c', code], capture_output=True, text=True).stdout
    pads = [(l.split()[1], *map(float, l.split()[2:])) for l in out.splitlines() if l.startswith('PAD')]
    if not pads:
        return False, 'no pads read'
    text = open(os.path.join(case, 'parts.scad')).read()
    mine = {}
    for key in ('back_pads', 'front_pads'):
        block = re.search(key + r' = \[(.*?)\];\n', text, re.S).group(1)
        pts = [tuple(map(float, t)) for t in re.findall(r'\[([\d.]+), ([\d.]+), ([\d.]+)\]', block)]
        for m in re.finditer(r'for \(i = \[0 : (\d+)\]\) \[([\d.]+) ([+-]) ([\d.]+) \* i, ([\d.]+), ([\d.]+)\]', block):
            n, x0, sign, step, y, r = m.groups()
            pts += [(float(x0) + (1 if sign == '+' else -1) * float(step) * i, float(y), float(r)) for i in range(int(n) + 1)]
        mine[key] = pts

    def has(lst, x, y, r):
        return any(abs(x - m[0]) < 0.05 and abs(y - m[1]) < 0.05 and m[2] >= r - 0.11 for m in lst)

    batt = [tuple(map(float, t)) for t in re.findall(r'\[([\d.]+), ([\d.]+), ([\d.]+), ([\d.]+)\]', re.search(r'batt_pads = \[(.*?)\];\n', text, re.S).group(1))]
    bt1 = [p[1:3] + p[4:6] for p in pads if p[0] == 'BT1']
    missing = [('BT1', b) for b in bt1 if not any(all(abs(i - j) < 0.05 for i, j in zip(b, m)) for m in batt)] + ([] if len(bt1) == len(batt) == 2 else ['BT1 count'])
    for ref, x, y, r, *_ in pads:
        # J1 is modelled as header pins, J3 is empty holes, H1 and H2 are the charger seat holes, BT1 is compared above
        if ref in ('J1', 'J3', 'H1', 'H2', 'BT1'):
            continue
        need = ['front_pads'] if ref in ('U2', 'U3') else ['back_pads']
        missing += [(ref, round(x, 2), round(y, 2)) for k in need if not has(mine[k], x, y, r)]
    allp = [(p[1], p[2]) for p in pads]
    extra = [m for k in mine for m in mine[k] if not any(abs(m[0] - x) < 0.05 and abs(m[1] - y) < 0.05 for x, y in allp)]
    j1 = [(x, y) for ref, x, y, r, *_ in pads if ref == 'J1']
    header = [(86.63 - 2.54 * n, y) for n in range(20) for y in (27.23, 29.77)]
    bad_j1 = [p for p in j1 if not any(abs(p[0] - h[0]) < 0.05 and abs(p[1] - h[1]) < 0.05 for h in header)]
    h1 = [(x, y) for ref, x, y, r, *_ in pads if ref in ('H1', 'H2')]
    ok = not missing and not extra and len(j1) == 40 and not bad_j1 and sorted((round(a, 2), round(b, 2)) for a, b in h1) == [(26.41, 33.77), (26.41, 51.55)]
    return ok, '%d drilled pads on the board; missing %s, extra %s, header %d/40, charger seat holes %s' % (
        len(pads), missing[:4], extra[:4], len(j1) - len(bad_j1), [(round(a, 2), round(b, 2)) for a, b in h1])
