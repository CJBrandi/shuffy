# -*- coding: utf-8 -*-
"""Write shuffy.kicad_sym and the one-page schematic from design.py. Every pin carries a net label; one name = one net."""
import math, os, uuid
import design as D
OUT = os.path.join(D.HERE, '..'); NS = uuid.UUID('73687566-6679-4000-8000-000000000001')
def uid(*a): return str(uuid.uuid5(NS, '/'.join(map(str, a))))
ROOT = uid('root')
def q(s): return '"' + str(s).replace('\\', '\\\\').replace('"', '\\"') + '"'
def f(x): s = ('%.4f' % x).rstrip('0').rstrip('.'); return '0' if s == '-0' else s
def font(hide=False, just=None, size=1.27): return '(effects (font (size %s %s))%s%s)' % (f(size), f(size), ' (justify %s)' % just if just else '', ' (hide yes)' if hide else '')
STROKE = '(stroke (width 0.254) (type default))'
def snap(v, g=2.54): return round(v / g) * g

def geom(sym):
    L = [p for p in sym['pins'] if p[3] == 'L']; R = [p for p in sym['pins'] if p[3] == 'R']; n = max(len(L), len(R))
    hw = max(7.62, math.ceil((max(len(p[1]) for p in L) + max([len(p[1]) for p in R] + [0])) * 1.1 / 2 / 2.54 + 1) * 2.54); top = (n - 1) * 1.27
    return hw, top + 2.54, [(-(hw + 2.54), top - i * 2.54, 0, p) for i, p in enumerate(L)] + [(hw + 2.54, top - i * 2.54, 180, p) for i, p in enumerate(R)]
def pin(etype, x, y, ang, length, name, num): return '(pin %s line (at %s %s %d) (length %s) (name %s %s) (number %s %s))' % (etype, f(x), f(y), ang, f(length), q(name), font(), q(num), font())
def line(*pts): return '(polyline (pts %s) %s (fill (type none)))' % (' '.join('(xy %s %s)' % (f(x), f(y)) for x, y in pts), STROKE)

def symbol(name, prefix=''):
    sym = D.SYMS[name]; k = sym['kind']; g, p = [], []
    if k == 'ic':
        hw, hh, pins = geom(sym); g.append('(rectangle (start %s %s) (end %s %s) %s (fill (type background)))' % (f(-hw), f(hh), f(hw), f(-hh), STROKE))
        p = [pin(pd[2], x, y, a, 2.54, pd[1], pd[0]) for x, y, a, pd in pins]
    else:
        n1, n2, reach = {'R': ('~', '~', 1.778), 'D': ('K', 'A', 2.54), 'C': ('~', '~', 3.302), 'CP': ('+', '-', 3.302)}[k]
        p = [pin('passive', -3.81, 0, 0, reach, n1, '1'), pin('passive', 3.81, 0, 180, reach, n2, '2')]
        if k == 'R': g = ['(rectangle (start -2.032 -0.762) (end 2.032 0.762) %s (fill (type none)))' % STROKE]
        if k in ('C', 'CP'): g = [line((-.508, 1.524), (-.508, -1.524)), line((.508, 1.524), (.508, -1.524))] + ([line((-2.032, 1.27), (-1.016, 1.27)), line((-1.524, 1.778), (-1.524, .762))] if k == 'CP' else [])
        if k == 'D': g = [line((1.27, 1.27), (1.27, -1.27), (-1.27, 0), (1.27, 1.27)), line((-1.27, 1.27), (-1.27, -1.27))]
    head = '(symbol %s%s (exclude_from_sim no) (in_bom yes) (on_board yes)' % (q(prefix + name), ' (pin_names (offset 1.016))' if k == 'ic' else ' (pin_numbers (hide yes)) (pin_names (offset 0) (hide yes))')
    props = ''.join(' (property %s %s (at 0 %s 0) %s)' % (q(a), q(b), y, font(h)) for a, b, y, h in (('Reference', {'R': 'R', 'D': 'D', 'C': 'C', 'CP': 'C'}.get(k, 'U'), '2.54', False), ('Value', name, '-2.54', False), ('Footprint', '', '0', True), ('Datasheet', '~', '0', True), ('Description', name, '0', True)))
    return '%s%s (symbol %s %s) (symbol %s %s))' % (head, props, q(name + '_0_1'), ' '.join(g), q(name + '_1_1'), ' '.join(p))
def flag(prefix=''):
    return ('(symbol %s (power) (pin_numbers (hide yes)) (pin_names (offset 0) (hide yes)) (exclude_from_sim no) (in_bom no) (on_board no) (property "Reference" "#FLG" (at 0 1.905 0) %s) (property "Value" "PWR_FLAG" (at 0 3.81 0) %s)'
            ' (property "Footprint" "" (at 0 0 0) %s) (property "Datasheet" "~" (at 0 0 0) %s) (property "Description" "tells ERC this net is driven" (at 0 0 0) %s) (symbol "PWR_FLAG_0_0" (pin power_out line (at 0 0 90) (length 0) (name "pwr" %s) (number "1" %s)))'
            ' (symbol "PWR_FLAG_0_1" %s))') % (q(prefix + 'PWR_FLAG'), font(True), font(), font(True), font(True), font(True), font(), font(), line((0, 0), (0, 1.27), (-1.016, 1.905), (0, 2.54), (1.016, 1.905), (0, 1.27)))

items = []
def label(net, x, y, side):
    items.append('(global_label %s (shape passive) (at %s %s %d) %s (uuid %s) (property "Intersheetrefs" "${INTERSHEET_REFS}" (at 0 0 0) %s))' % (q(net), f(x), f(y), 180 if side == 'L' else 0, font(just='right' if side == 'L' else 'left'), q(uid('gl', len(items))), font(True)))
def text(s, x, y, size): items.append('(text %s (exclude_from_sim no) (at %s %s 0) %s (uuid %s))' % (q(s), f(x), f(y), font(just='left bottom', size=size), q(uid('tx', len(items)))))
def instance(lib, ref, x, y, props, nums, bom='yes'):
    s = '(symbol (lib_id %s) (at %s %s 0) (unit 1) (exclude_from_sim no) (in_bom %s) (on_board %s) (dnp no) (uuid %s)' % (q(D.NAME + ':' + lib), f(x), f(y), bom, bom, q(uid('sym', ref)))
    s += ''.join(' (property %s %s (at %s %s 0) %s)' % (q(n), q(v), f(px), f(py), font(h, j)) for n, v, px, py, h, j in props) + ''.join(' (pin %s (uuid %s))' % (q(n), q(uid('pin', ref, n))) for n in nums)
    items.append(s + ' (instances (project %s (path %s (reference %s) (unit 1)))))' % (q(D.NAME), q('/' + ROOT), q(ref)))
def place(p, x, y):
    sym = D.SYMS[p['sym']]
    if sym['kind'] == 'ic':
        hw, hh, pins = geom(sym); pos = [(pd[0], x + px, y - py, 'L' if a == 0 else 'R') for px, py, a, pd in pins]; r, v = (x - hw, y - hh - 1.2, 'left bottom'), (x - hw, y + hh + 2.6, 'left bottom')
    else: pos = [('1', x - 3.81, y, 'L'), ('2', x + 3.81, y, 'R')]; r, v = (x, y - 3.4, None), (x, y + 2.4, None)
    instance(p['sym'], p['ref'], x, y, [('Reference', p['ref'], r[0], r[1], False, r[2]), ('Value', p['value'], v[0], v[1], False, v[2]), ('Footprint', p['fp'], x, y, True, None), ('Datasheet', '~', x, y, True, None), ('Description', p['desc'], x, y, True, None)], [n[0] for n in pos])
    for n, px, py, side in pos:
        if p['pins'][n]: label(p['pins'][n], px, py, side)
        else: items.append('(no_connect (at %s %s) (uuid %s))' % (f(px), f(py), q(uid('nc', p['ref'], n))))

def main():
    open(os.path.join(OUT, D.NAME + '.kicad_sym'), 'w').write('(kicad_symbol_lib (version 20231120) (generator "shuffy_gen") (generator_version "8.0")\n%s\n)\n' % '\n'.join([symbol(n) for n in D.SYMS] + [flag()]))
    groups = []
    for p in D.PARTS:
        if not groups or groups[-1][0] != p['group']: groups.append((p['group'], []))
        groups[-1][1].append(p)
    text('shuffy %s: Pi Zero 2 W music player board' % D.REV, 20.32, 20.32, 3)
    cols = [(20.32, 33.02), (111.76, 33.02), (289.56, 33.02), (205.74, 33.02)]; place_in = [0, 0, 1, 2, 2, 2, 2, 2, 0, 3]; y = [c[1] for c in cols]     # column for each group
    for (title, ps), c in zip(groups, place_in):
        x0 = cols[c][0]; text(title, x0, y[c], 1.6); y[c] += 7.62
        for p in ps:
            hh = geom(D.SYMS[p['sym']])[1] if D.SYMS[p['sym']]['kind'] == 'ic' else 2.54
            place(p, snap(x0 + 45.72), snap(y[c] + hh)); y[c] = snap(y[c] + 2 * hh) + 7.62
        y[c] += 7.62
    fx, fy = snap(cols[0][0] + 45.72), snap(y[0] + 5.08); instance('PWR_FLAG', '#FLG1', fx, fy, [('Reference', '#FLG1', fx, fy - 5, True, None), ('Value', 'PWR_FLAG', fx, fy - 3.5, False, None), ('Footprint', '', 0, 0, True, None), ('Datasheet', '~', 0, 0, True, None)], ['1'], 'no'); label('GND', fx, fy, 'R')
    open(os.path.join(OUT, D.NAME + '.kicad_sch'), 'w').write('\n'.join(['(kicad_sch (version 20231120) (generator "eeschema") (generator_version "8.0")', '(uuid %s) (paper "A3")' % q(ROOT),
        '(title_block (title "shuffy") (date %s) (rev %s) (company "") (comment 1 "Generated from hardware/gen/design.py"))' % (q(D.DATE), q(D.REV)),
        '(lib_symbols %s)' % '\n'.join([symbol(n, D.NAME + ':') for n in D.SYMS] + [flag(D.NAME + ':')])] + items + ['(sheet_instances (path "/" (page "1")))', ')']) + '\n')
    for kind, ext in (('sym', 'kicad_sym'), ('fp', 'pretty')):
        open(os.path.join(OUT, kind + '-lib-table'), 'w').write('(%s_lib_table\n  (version 7)\n  (lib (name "%s")(type "KiCad")(uri "${KIPRJMOD}/%s.%s")(options "")(descr ""))\n)\n' % (kind, D.NAME, D.NAME, ext))
if __name__ == '__main__': main()
