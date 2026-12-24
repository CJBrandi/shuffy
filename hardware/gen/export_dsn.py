# -*- coding: utf-8 -*-
"""Board -> Freerouting. The router keeps 0.2 mm from edges, the board wants 0.3: it gets a copy with every edge moved in by 0.26."""
from pcblib import *
from outline import outline
b = pcbnew.LoadBoard(BOARD_FILE)
for s in [s for s in b.GetDrawings() if s.GetLayer() == pcbnew.Edge_Cuts]: b.Delete(s)
outline(Brd(b), .26)
if not pcbnew.ExportSpecctraDSN(b, sys.argv[1]): raise SystemExit('DSN export failed')
