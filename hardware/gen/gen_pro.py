# -*- coding: utf-8 -*-
"""Write shuffy.kicad_pro: design rules. Wide enough for the cheapest 2-layer service of any fab and for hand soldering."""
import json, os
import design as D
def cls(name, track, prio): return {"name": name, "priority": prio, "clearance": 0.2, "track_width": track, "via_diameter": 0.8, "via_drill": 0.4, "diff_pair_width": 0.3, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25,
    "microvia_diameter": 0.3, "microvia_drill": 0.1, "bus_width": 12, "wire_width": 6, "line_style": 0, "pcb_color": "rgba(0, 0, 0, 0.000)", "schematic_color": "rgba(0, 0, 0, 0.000)"}
pro = {"board": {"design_settings": {
    "defaults": {"copper_line_width": 0.2, "copper_text_size_h": 1.0, "copper_text_size_v": 1.0, "copper_text_thickness": 0.15, "silk_line_width": 0.12, "silk_text_size_h": 0.8, "silk_text_size_v": 0.8, "silk_text_thickness": 0.13},
    "rules": {"max_error": 0.005, "min_clearance": 0.2, "min_copper_edge_clearance": 0.3, "min_hole_clearance": 0.28, "min_hole_to_hole": 0.5, "min_resolved_spokes": 1, "min_silk_clearance": 0.0, "min_text_height": 1.0, "min_text_thickness": 0.15,
              "min_through_hole_diameter": 0.4, "min_track_width": 0.2, "min_via_annular_width": 0.2, "min_via_diameter": 0.8, "solder_mask_to_copper_clearance": 0.0, "use_height_for_length_calcs": False},
    # The leads of C3-C6 and two of U4 end under the charger on purpose (check.py allows only those). Names under a part are printed on purpose: they are read before the part goes on.
    # One peg hole of J2 reaches 0.2 under U2: the peg ends 0.8 before it (assembly/check.sh tests that with the real shapes).
    "rule_severities": {"pth_inside_courtyard": "ignore", "npth_inside_courtyard": "ignore", "silk_overlap": "ignore", "silk_over_copper": "ignore", "silk_edge_clearance": "ignore", "lib_footprint_mismatch": "ignore"},
    "track_widths": [0.0, 0.3, 0.6], "via_dimensions": [{"diameter": 0.0, "drill": 0.0}, {"diameter": 0.8, "drill": 0.4}]}},
  "meta": {"filename": D.NAME + ".kicad_pro", "version": 3},
  "net_settings": {"classes": [cls("Default", 0.25, 2147483647), cls("PWR", 1.0, 0), cls("AUDIO", 0.4, 1)], "meta": {"version": 4}, "net_colors": None, "netclass_assignments": None,
                   "netclass_patterns": [{"netclass": "PWR", "pattern": n} for n in D.PWR] + [{"netclass": "AUDIO", "pattern": n} for n in D.AUDIO]},
  "schematic": {"legacy_lib_dir": "", "legacy_lib_list": []}, "sheets": [], "text_variables": {}}
json.dump(pro, open(os.path.join(D.HERE, '..', D.NAME + '.kicad_pro'), 'w'), indent=2)
