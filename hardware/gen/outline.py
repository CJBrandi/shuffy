# -*- coding: utf-8 -*-
"""The board's shape: L-shaped, rounded corners, a notch for the headphone jack. `inset` moves every edge inwards."""
import design as D
def corners(inset=0.0):
    """(x, y, radius), anticlockwise from bottom left"""
    n, d, R = D.NOTCH[0] / 2, D.NOTCH[1], D.RAD
    c = [(0, 0, R), (D.W, 0, R), (D.W, D.PI_EDGE, R), (D.PI_X, D.PI_EDGE, 1.5), (D.PI_X, D.H, R), (0, D.H, R), (0, D.JACK_Y + n, 0), (d, D.JACK_Y + n, .6), (d, D.JACK_Y - n, .6), (0, D.JACK_Y - n, 0)]
    sg = lambda v: (v > 0) - (v < 0); out = []
    for i, (x, y, r) in enumerate(c):
        (ax, ay, _), (bx, by, _) = c[i - 1], c[(i + 1) % len(c)]; ux, uy, vx, vy = sg(x - ax), sg(y - ay), sg(bx - x), sg(by - y)
        inner = ux * vy - uy * vx < 0          # a corner that points into the board
        out.append((x + inset * (-uy - vy), y + inset * (ux + vx), max(0, r + (inset if inner else -inset)) if r else 0))
    return out
def outline(B, inset=0.0):
    c = corners(inset); sg = lambda v: (v > 0) - (v < 0); ends = []
    for i, (x, y, r) in enumerate(c):
        (ax, ay, _), (bx, by, _) = c[i - 1], c[(i + 1) % len(c)]; ux, uy, vx, vy = [sg(v) * r for v in (ax - x, ay - y, bx - x, by - y)]; s, e, k = (x + ux, y + uy), (x + vx, y + vy), 1 - .5 ** .5
        if r: B.edge_arc(0, s, (x + (ux + vx) * k, y + (uy + vy) * k), e)
        ends.append((s, e))
    for i in range(len(c)): B.edge_line(ends[i - 1][1], ends[i][0])
