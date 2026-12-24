# -*- coding: utf-8 -*-
"""Helpers shared by the PCB generator scripts (KiCad bundled python)."""
import os, sys, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from sexpr import parse, find, first
import design as D

HW = os.path.abspath(os.path.join(D.HERE, '..'))
PRETTY = os.path.join(HW, D.NAME + '.pretty')
BOARD_FILE = os.environ.get('SHUFFY_BOARD') or os.path.join(HW, D.NAME + '.kicad_pcb')
OX, OY = 60.0, 140.0          # KiCad coordinates of the world origin (the Pi's corner)
mm = pcbnew.FromMM
toMM = pcbnew.ToMM

def P(x, y):
    """frame P (mm, Y up) -> KiCad VECTOR2I"""
    return pcbnew.VECTOR2I(mm(OX + x), mm(OY - y))
def toP(v):
    return (toMM(v.x) - OX, OY - toMM(v.y))

LAYER = {'F': pcbnew.F_Cu, 'In1': pcbnew.In1_Cu, 'In2': pcbnew.In2_Cu, 'In3': pcbnew.In3_Cu, 'In4': pcbnew.In4_Cu, 'B': pcbnew.B_Cu}

def read_netlist(path=os.path.join(D.HERE, D.NAME + '.net')):
    root = parse(open(path).read())
    comps = {}
    for c in find(first(root, 'components'), 'comp'):
        ref = first(c, 'ref')[1]
        sp = first(c, 'sheetpath')
        comps[ref] = dict(ref=ref, value=first(c, 'value')[1], footprint=first(c, 'footprint')[1],
                          sheet_tstamps=first(sp, 'tstamps')[1], sheet_names=first(sp, 'names')[1],
                          tstamp=first(c, 'tstamps')[1],
                          fields={f[1][1]: (f[2] if len(f) > 2 else '') for f in find(first(c, 'fields') or [], 'field')})
    nets = {}
    for n in find(first(root, 'nets'), 'net'):
        name = first(n, 'name')[1]
        nets[name] = [(first(nd, 'ref')[1], first(nd, 'pin')[1]) for nd in find(n, 'node')]
    return comps, nets

class Brd(object):
    def __init__(self, board):
        self.b = board
        self.fps = {}
        for fp in board.GetFootprints():
            self.fps[fp.GetReference()] = fp
        self.nets = {}
        for name, ni in board.GetNetsByName().items():
            self.nets[str(name)] = ni

    # ---------------- nets
    def net(self, name):
        if name not in self.nets:
            ni = pcbnew.NETINFO_ITEM(self.b, name)
            self.b.Add(ni)
            self.nets[name] = ni
        return self.nets[name]

    # ---------------- footprints
    def add_fp(self, ref, fpname, x, y, rot=0, side='F', value='', fields=None):
        fp = pcbnew.FootprintLoad(PRETTY, fpname)
        if fp is None:
            raise SystemExit('footprint not found: ' + fpname)
        fp.SetFPID(pcbnew.LIB_ID(D.NAME, fpname))
        fp.SetReference(ref)
        fp.SetValue(value)
        fp.SetPosition(P(x, y))
        for k, v in (fields or {}).items():
            fp.SetField(k, v)
            try:
                fld = fp.GetField(k)
                if fld: fld.SetVisible(False)
            except Exception:
                pass
        self.b.Add(fp)
        if side == 'B':
            fp.Flip(P(x, y), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
        fp.SetOrientationDegrees(rot)
        self.fps[ref] = fp
        return fp

    def move(self, ref, x, y, rot=None):
        fp = self.fps[ref]
        if rot is not None:
            fp.SetOrientationDegrees(rot)
        fp.SetPosition(P(x, y))

    def pad(self, ref, num):
        for p in self.fps[ref].Pads():
            if p.GetNumber() == str(num):
                return p
        raise KeyError('%s pad %s' % (ref, num))

    def pp(self, ref, num):
        return toP(self.pad(ref, num).GetPosition())

    def pad_to(self, ref, num, x, y):
        """translate footprint so that pad `num` sits at (x, y)"""
        fp = self.fps[ref]
        px, py = self.pp(ref, num)
        cx, cy = toP(fp.GetPosition())
        fp.SetPosition(P(cx + x - px, cy + y - py))

    def crt(self, ref):
        fp = self.fps[ref]
        lay = pcbnew.B_CrtYd if fp.IsFlipped() else pcbnew.F_CrtYd
        bb = fp.GetCourtyard(lay).BBox()
        x1, y1 = toP(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetBottom()))
        x2, y2 = toP(pcbnew.VECTOR2I(bb.GetRight(), bb.GetTop()))
        return (x1, y1, x2, y2)

    # ---------------- copper
    def track(self, net, pts, w=0.1, layer='F'):
        ni = self.net(net)
        for a, b in zip(pts[:-1], pts[1:]):
            if abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6:
                continue
            t = pcbnew.PCB_TRACK(self.b)
            t.SetStart(P(*a)); t.SetEnd(P(*b)); t.SetWidth(mm(w)); t.SetLayer(LAYER[layer]); t.SetNet(ni); t.SetLocked(True)
            self.b.Add(t)

    def via(self, net, x, y, dia=0.45, drill=0.2):
        v = pcbnew.PCB_VIA(self.b)
        v.SetPosition(P(x, y)); v.SetViaType(pcbnew.VIATYPE_THROUGH)
        v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        v.SetDrill(mm(drill))
        try:
            v.SetWidth(pcbnew.F_Cu, mm(dia))
        except TypeError:
            v.SetWidth(mm(dia))
        v.SetNet(self.net(net)); v.SetLocked(True)
        self.b.Add(v)
        return v

    def zone(self, net, layer, pts, name='', prio=0, clearance=0.15, minw=0.15, solid=True, keepout=None):
        z = pcbnew.ZONE(self.b)
        if isinstance(layer, (list, tuple)):
            ls = pcbnew.LSET()
            for l in layer: ls.AddLayer(LAYER[l] if l in LAYER else l)
            z.SetLayerSet(ls)
        else:
            z.SetLayer(LAYER[layer])
        o = z.Outline(); o.NewOutline()
        for x, y in pts:
            v = P(x, y); o.Append(v.x, v.y)
        z.SetZoneName(name)
        if keepout:
            z.SetIsRuleArea(True)
            z.SetDoNotAllowTracks(keepout.get('tracks', True)); z.SetDoNotAllowVias(keepout.get('vias', True))
            z.SetDoNotAllowPads(keepout.get('pads', False))
            if hasattr(z, 'SetDoNotAllowZoneFills'): z.SetDoNotAllowZoneFills(keepout.get('copper', True))
            else: z.SetDoNotAllowCopperPour(keepout.get('copper', True))
            z.SetDoNotAllowFootprints(keepout.get('footprints', True))
        else:
            z.SetNet(self.net(net))
            z.SetAssignedPriority(prio)
            z.SetLocalClearance(mm(clearance)); z.SetMinThickness(mm(minw))
            z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL if solid else pcbnew.ZONE_CONNECTION_THERMAL)
            z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        self.b.Add(z)
        return z

    def text(self, s, x, y, layer, size=0.8, thick=0.12, rot=0, mirror=False):
        t = pcbnew.PCB_TEXT(self.b)
        t.SetText(s); t.SetPosition(P(x, y)); t.SetLayer(layer)
        t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(max(size, 1.0)))); t.SetTextThickness(mm(max(thick, .15)))      # width, height; 1.0 high and 0.15 lines is the least a cheap fab prints cleanly
        t.SetTextAngleDegrees(rot)
        if mirror: t.SetMirrored(True)
        self.b.Add(t)
        return t

    def edge_line(self, a, b, layer=pcbnew.Edge_Cuts, w=0.05):
        s = pcbnew.PCB_SHAPE(self.b); s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(P(*a)); s.SetEnd(P(*b)); s.SetLayer(layer); s.SetWidth(mm(w)); self.b.Add(s)

    def edge_arc(self, c, start, mid, end, layer=pcbnew.Edge_Cuts, w=0.05):
        s = pcbnew.PCB_SHAPE(self.b); s.SetShape(pcbnew.SHAPE_T_ARC)
        s.SetArcGeometry(P(*start), P(*mid), P(*end)); s.SetLayer(layer); s.SetWidth(mm(w)); self.b.Add(s)

    def circle(self, c, r, layer, w=0.1):
        s = pcbnew.PCB_SHAPE(self.b); s.SetShape(pcbnew.SHAPE_T_CIRCLE)
        s.SetCenter(P(*c)); s.SetEnd(P(c[0] + r, c[1])); s.SetLayer(layer); s.SetWidth(mm(w)); self.b.Add(s)

def circle_pts(cx, cy, r, n=24):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]

def seglen(pts):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts[:-1], pts[1:]))
