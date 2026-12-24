import pcbnew, json, sys
b = pcbnew.LoadBoard(sys.argv[1]); mm = pcbnew.ToMM; o = []
for f in b.GetFootprints():
    for p in f.Pads():
        q = p.GetPosition(); s = p.GetBoundingBox(); d = p.GetDrillSize(); r = round(p.GetOrientationDegrees()) % 180 == 90
        if d.x: o.append(dict(ref=f.GetReference(), num=p.GetNumber(), x=mm(q.x) - 60, y=140 - mm(q.y), sx=mm(s.GetWidth()), sy=mm(s.GetHeight()), dx=mm(d.y if r else d.x), dy=mm(d.x if r else d.y)))
json.dump(o, open(sys.argv[2], 'w')); print(len(o), 'drilled pads')
