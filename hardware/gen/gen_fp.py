# -*- coding: utf-8 -*-
"""Write shuffy.pretty: the modules from design.py, plus KiCad's own encoder, resistor and diode footprints with bigger pads. y points down here."""
import os, re, shutil
import design as D
KFP = '/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints/'
OUT = os.path.abspath(os.path.join(D.HERE, '..', D.NAME + '.pretty')); SHP = os.path.abspath(os.path.join(D.HERE, '..', D.NAME + '.3dshapes'))
def text(s, x, y, size=0.8, rot=0, layer='F.SilkS', thick=None):
    return '\t(fp_text user "%s" (at %.3f %.3f %d) (layer "%s") (effects (font (size %s %s) (thickness %.2f))%s))' % (s, x, y, rot, layer, max(size, 1.0), size, max(thick or size * .16, .15), ' (justify mirror)' if layer[0] == 'B' else '')
def both(s, x, y, size=0.8, rot=0): return [text(s, x, y, size, rot), text(s, x, y, size, rot, 'B.SilkS')]
def rect(x0, y0, x1, y1, layer='F.SilkS', w=.15): return '\t(fp_rect (start %.3f %.3f) (end %.3f %.3f) (stroke (width %s) (type solid)) (fill none) (layer "%s"))' % (x0, y0, x1, y1, w, layer)
def line(x0, y0, x1, y1, layer='F.SilkS', w=.15): return '\t(fp_line (start %.3f %.3f) (end %.3f %.3f) (stroke (width %s) (type solid)) (layer "%s"))' % (x0, y0, x1, y1, w, layer)
def crt(x0, y0, x1, y1): return rect(x0, y0, x1, y1, 'F.CrtYd', .05)
def hole(num, x, y, size, drill, shape='circle'): return '\t(pad "%s" thru_hole %s (at %.3f %.3f) (size %s) (drill %s) (layers "*.Cu" "*.Mask"))' % (num, shape, x, y, size, drill)
def boxes(name, parts):
    o = ['#VRML V2.0 utf8']; k = 1 / 2.54
    for x0, y0, x1, y1, z0, z1, c in parts:
        o.append('Transform { translation %.4f %.4f %.4f children Shape { appearance Appearance { material Material { diffuseColor %s %s %s } } geometry Box { size %.4f %.4f %.4f } } }' % ((x0 + x1) / 2 * k, -(y0 + y1) / 2 * k, (z0 + z1) / 2 * k, c[0], c[1], c[2], abs(x1 - x0) * k, abs(y1 - y0) * k, (z1 - z0) * k))
    open(os.path.join(SHP, name + '.wrl'), 'w').write('\n'.join(o) + '\n')
def write(name, desc, items, model=None):
    m = []
    if model: boxes(name, model); m = ['\t(model "${KIPRJMOD}/%s.3dshapes/%s.wrl" (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))' % (D.NAME, name)]
    open(os.path.join(OUT, name + '.kicad_mod'), 'w').write('\n'.join(['(footprint "%s" (version 20240108) (generator "shuffy_gen") (layer "F.Cu")' % name, '\t(descr "%s")' % desc, '\t(attr through_hole)',
        '\t(fp_text reference "REF**" (at 0 0 0) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))', '\t(fp_text value "%s" (at 0 1.5 0) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))' % name] + items + m) + '\n)\n')
GREY, BLACK, BLUE, IVORY, RED = (.75, .75, .75), (.06, .06, .07), (.05, .12, .35), (.9, .85, .7), (.8, .1, .1)
USED = {k: {n for p in D.PARTS if p['sym'] == k for num, n in D.pin_names(k).items() if p['pins'][num]} for k in D.MOD}
BIG = {'DAC': [(23.6, 7.2, 30.4, 13.2, 0, 5, BLACK), (30.4, 7.7, 32.4, 12.7, .2, 4.8, BLACK), (9, 8, 15.5, 14.5, 0, 1.0, BLACK)],      # x, y down from top-left
       'CHG': [(-1.1, 5.0, 6.2, 14.0, 0, 3.2, GREY), (16.5, 5.5, 24.0, 13.5, 0, 5.5, BLACK)], 'BST': [(1.2, 6.5, 6.2, 11.5, 0, 4.0, (.3, .3, .3))]}
def mod(k):
    m = D.MOD[k]; w, h = m['w'] / 2, m['h'] / 2; it = []; pins = m['pins']
    for i, (n, x, y, d) in enumerate(pins):
        fx, fy = x - w, h - y; it.append(hole(i + 1, fx, fy, '1.9 1.9', d, 'rect' if i == 0 else 'circle'))
        s = n if n in USED[k] else n.lower()
        dy = (-1 if fy > 0 else 1) * (1.5 + .36 * len(n)); it += both(s, fx, fy + dy, .8, 90) if k != 'CHG' else [text(s, fx, fy + dy, .8, 90), text(s, fx, fy - dy - (.4 if fy > 0 else -.4), .8, 90, 'B.SilkS')]      # charger: on the screen side the names stand on the other side of the holes, away from C3
    it += [rect(-w, -h, w, h), crt(-w, -h, w, h)]
    if k == 'CHG': it += [text('CHARGER', 0.2, -4.6, 1.0, 90), text('4410', 0.2, 4.0, 1.0, 90), text('< USB-C', -7.9, .2, 1.0, 90)]
    elif k == 'BST': it += [text('5 V BOOST', 0, -3.0, .9), text('Adafruit 4654', 0, -1.2, .7)]
    else: it += [text(m['title'], 2, 0, 1.5), text(m['part'], 2, 2.4, 1.0), text('unused jack', 9.6, -4.1, .9)]
    z = 2.5; plast = [(min(p[1] for p in g) - w - 1.27, h - min(p[2] for p in g) + 1.27, max(p[1] for p in g) - w + 1.27, h - max(p[2] for p in g) - 1.27, 0, z, BLACK) for g in ({'DAC': (pins[:8], pins[8:])}.get(k, (pins,)))]
    write('MOD_' + k, '%s, %s' % (m['part'], m['title']), it, plast + [(-w, -h, w, h, z, z + 1.6, BLACK)] + [(a - w, b - h, c - w, d - h, z + 1.6 + e, z + 1.6 + f, col) for a, b, c, d, e, f, col in BIG[k]])

def main():
    for d in (OUT, SHP): shutil.rmtree(d, True); os.makedirs(d)
    for k in D.MOD: mod(k)
    # encoder: KiCad's, moved so that the shaft is the origin
    s = open(KFP + 'Rotary_Encoder.pretty/RotaryEncoder_Alps_EC11E-Switch_Vertical_H20mm.kicad_mod').read(); it = []
    for num, sh, x, y, size, dr in (('A', 'rect', 0, 0, '2 2', '1.1'), ('C', 'circle', 0, 2.5, '2 2', '1.1'), ('B', 'circle', 0, 5, '2 2', '1.1'), ('S1', 'circle', 14.5, 5, '2 2', '1.1'), ('S2', 'circle', 14.5, 0, '2 2', '1.1'), ('MP', 'rect', 7.5, -3.1, '3.2 2', 'oval 2.8 1.5'), ('MP', 'rect', 7.5, 8.1, '3.2 2', 'oval 2.8 1.5')):
        assert re.search(r'\(pad "%s" thru_hole \w+\s+\(at %s %s\)' % (num, x, y), s), num          # still what KiCad's library says
        if num == 'MP': size, dr, y = '4.9 2.6', 'oval 3.8 1.9', y + (-.3 if y < 0 else .3)      # wider and 0.3 further out: Bourns PEC11R tabs sit at 6.25-6.45, Alps ones at 5.6
        it.append(hole(num, x - 7.5, y - 2.5, size, dr, sh))
    it += [rect(-6.2, -5.9, 6.2, 5.9), crt(-8.6, -6.9, 8.1, 6.9), text('KNOB', 0, -1.2, 1.6), text('hold = on', 0, 1.4, 1.0)]
    write('ENCODER_EC11', 'EC11 rotary encoder with switch, KiCad RotaryEncoder_Alps_EC11E-Switch_Vertical_H20mm, origin at the shaft', it, [(-6.6, -6.25, 6.6, 6.25, 0, 6.5, GREY), (-3.5, -3.5, 3.5, 3.5, 6.5, 11.5, GREY), (-2.6, -2.6, 2.6, 2.6, 11.5, 21.5, (.85, .85, .85))])
    # headphone jack: maker's drawing (SJ1-352XN, "PCB layout, top view"). Origin = sleeve pin, nose towards +y, board edge at y 4.5
    it = [hole('S', 0, 0, '2.6 1.9', 'oval 1.6 0.8', 'oval'), hole('R', -5, -5, '1.9 2.6', 'oval 0.8 1.6', 'oval'), hole('T', 5, -5, '1.9 2.6', 'oval 0.8 1.6', 'oval')]
    it += ['\t(pad "" np_thru_hole circle (at %s %s) (size 1.2 1.2) (drill 1.2) (layers "*.Cu" "*.Mask"))' % p for p in ((-5, 0), (-5, 2.5), (5, 0), (5, 2.5), (0, -5))]
    it += [rect(-6, -7.7, 6, 3.3), crt(-6.1, -7.8, 6.1, 4.4), text('PHONES', 0, -2.6, 1.0)]
    write('JACK_SJ1_3523N', '3.5 mm headphone jack, Same Sky SJ1-3523N', it, [(-6, -7.7, 6, 3.3, 0, 5, BLACK), (-4.5, 3.3, 4.5, 4.5, 0, 5, BLACK), (-2.5, 3.3, 2.5, 5.3, 0, 5, BLACK), (-3, 5.3, 3, 6.3, -.5, 5.5, GREY)])
    it = [hole(i + 1, -8.89 + 2.54 * i, 0, '1.75 1.75', '1.0', 'rect' if i == 0 else 'circle') for i in range(8)] + [crt(-10.1, -1.1, 10.1, 1.1)]
    write('SPARE_8P', 'eight spare Pi pins, nothing fitted', it)
    # Pi header: pin 1 bottom left, even pins on top
    it = [hole(n, -24.13 + 2.54 * ((n - 1) // 2), 1.27 if n % 2 else -1.27, '1.75 1.75', '1.05', 'rect' if n == 1 else 'circle') for n in D.PI]
    it += [text('1', -26.0, 1.4, 1.0), text('2', -26.0, -1.3, 1.0), text('1', -26.0, 1.4, 1.0, 0, 'B.SilkS'), text('2', -26.0, -1.3, 1.0, 0, 'B.SilkS'), crt(-25.6, -2.55, 25.6, 2.55)]
    write('PI_ZERO_HEADER', 'Raspberry Pi Zero 2 W behind the board, header pins come up through these holes', it, [(-32.5, -3.5, 32.5, 26.5, -1.6 - 2.5 - 1.4, -1.6 - 2.5, (.05, .35, .15)), (-25.4, -2.54, 25.4, 2.54, -1.6 - 2.5, -1.6, BLACK), (16.5, 21.5, 26.5, 27, -4.1, -1.3, GREY), (4.9, 21.5, 12.9, 27, -4.1, -1.3, GREY), (-25.7, 19, -14.5, 27, -4.1, -.9, GREY)]
          + [(-24.13 + 2.54 * i - .32, y - .32, -24.13 + 2.54 * i + .32, y + .32, -1.6, 2.0, (.85, .65, .2)) for i in range(20) for y in (-1.27, 1.27)])
    it = [hole(i + 1, -7.62 + 2.54 * i, 0, '1.75 1.75', '1.0', 'rect' if i == 0 else 'circle') for i in range(7)] + [crt(-8.9, -1.1, 8.9, 1.1)]
    write('OLED_7P', '1.3 inch SPI OLED, 7 pins', it, [(-17.7, -1.5, 17.7, 32.0, 6.0, 7.2, BLUE), (-17.3, 3.5, 17.3, 26.5, 7.2, 8.7, BLACK), (-14.7, 5.5, 14.7, 20.2, 8.7, 8.72, (.2, .5, .7)), (-8.9, -1.27, 8.9, 1.27, 0, 6.0, IVORY)])
    # audio parts
    xy = {1: (3.81, -3.81), 2: (1.27, -3.81), 3: (-1.27, -3.81), 4: (-3.81, -3.81), 5: (-3.81, 3.81), 6: (-1.27, 3.81), 7: (1.27, 3.81), 8: (3.81, 3.81)}      # notch to the right
    it = [hole(n, x, y, '1.7 1.7', '0.9', 'rect' if n == 1 else 'circle') for n, (x, y) in xy.items()] + [rect(-4.9, -2.6, 4.9, 2.6), line(4.4, -2.6, 4.4, 2.6, w=.3), crt(-5.2, -4.8, 5.2, 4.8), text('4556', -.6, .3, 1.1), text('1', 5.5, -3.8, 1.0)]
    write('DIP8', 'DIP-8, notch to the right', it, [(-4.9, -3.2, 4.9, 3.2, .5, 4.2, BLACK)])
    it = [hole(1, -2.5, 0, '1.8 1.8', '0.9'), hole(2, 2.5, 0, '1.8 1.8', '0.9'), line(-1.4, -1.25, 1.4, -1.25), line(-1.4, 1.25, 1.4, 1.25), crt(-3.5, -1.35, 3.5, 1.35)]
    write('C_1U', '1 uF ceramic, 5 mm pitch', it, [(-2, -1.25, 2, 1.25, 2.0, 7.5, (.85, .6, .2))])
    it = [hole(1, -1.25, 0, '1.7 1.7', '0.9', 'rect'), hole(2, 1.25, 0, '1.7 1.7', '0.9'), '\t(fp_circle (center 0 0) (end 3.25 0) (stroke (width 0.15) (type solid)) (fill none) (layer "F.SilkS"))', '\t(fp_circle (center 0 0) (end 3.4 0) (stroke (width 0.05) (type solid)) (fill none) (layer "F.CrtYd"))', text('+', -1.4, -1.7, 1.2)]
    write('CP_220U', '220 uF 6.3 V electrolytic, 6.3 x 7', it, [(-2.6, -2.6, 2.6, 2.6, 0, 7.0, (.1, .15, .3))])
    pad = lambda n, x: '\t(pad "%d" smd rect (at %.2f 0) (size 1.3 1.9) (layers "F.Cu" "F.Mask"))' % (n, x)
    write('JUMPER3', 'solder blob: join the middle to one side', [pad(1, -1.55), pad(2, 0), pad(3, 1.55), crt(-2.4, -1.1, 2.4, 1.1)])
    write('BATT_WIRES', 'Battery wires', [hole(1, -3, 0, '4.6 6.0', '1.5', 'rect'), hole(2, 3, 0, '4.6 6.0', '1.5', 'roundrect').replace(' (drill', ' (roundrect_rratio 0.3) (drill'), crt(-5.35, -3.05, 5.35, 3.05)], [(-3.7, -.7, -2.3, .7, .1, 1.0, RED), (2.3, -.7, 3.7, .7, .1, 1.0, BLACK)])
    write('R_7.62mm', 'Resistor 1/4 W lying flat', [hole(1, -3.81, 0, '1.8 1.8', '0.9'), hole(2, 3.81, 0, '1.8 1.8', '0.9'), rect(-2.8, -1.2, 2.8, 1.2, w=.15), crt(-4.75, -1.26, 4.75, 1.26)], [(-3.9, -.25, 3.9, .25, 1.0, 1.5, GREY), (-3.15, -1.2, 3.15, 1.2, 0, 2.4, (.45, .65, .8))])
    dio = lambda px, pad_, dr, bx, by: [hole(1, -px, 0, pad_, dr, 'rect'), hole(2, px, 0, pad_, dr), rect(-bx, -by, bx, by, w=.15), line(-bx + .5, -by, -bx + .5, by, w=.35), crt(-px - 1.0 - (px > 5) * .6, -by - .1, px + 1.0 + (px > 5) * .6, by + .1)]
    write('D_DO35', '1N4148, band = pin 1', dio(3.81, '1.8 1.8', '0.9', 2.4, 1.0), [(-3.9, -.25, 3.9, .25, .75, 1.25, GREY), (-2, -1, 2, 1, 0, 2, (.75, .4, .2)), (-1.7, -1.02, -1.2, 1.02, 0, 2.03, BLACK)])
    write('PEG', 'peg of the printed charger seat', ['\t(pad "" np_thru_hole circle (at 0 0) (size 2.6 2.6) (drill 2.6) (layers "*.Cu" "*.Mask"))', '\t(fp_circle (center 0 0) (end 1.5 0) (stroke (width 0.05) (type solid)) (fill none) (layer "F.CrtYd"))'])
    print('footprints:', len(os.listdir(OUT)))
if __name__ == '__main__': main()
