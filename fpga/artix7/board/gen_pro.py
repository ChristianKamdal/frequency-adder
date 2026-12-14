"""Write fm_a7_board.kicad_pro: design rules and the net classes of design.NET_CLASSES with their net patterns."""
import json, re
import design as D
root = re.search(r'\(uuid ([0-9a-f-]+)\)', open('fm_a7_board.kicad_sch').read()).group(1)
def cls(name, tw, cl, vd, vdr, prio, gap=0.25):
    return {"name": name, "clearance": cl, "track_width": tw, "via_diameter": vd, "via_drill": vdr,
            "diff_pair_gap": gap, "diff_pair_via_gap": 0.25, "diff_pair_width": tw, "line_style": 0,
            "microvia_diameter": 0.3, "microvia_drill": 0.1, "pcb_color": "rgba(0, 0, 0, 0.000)",
            "schematic_color": "rgba(0, 0, 0, 0.000)", "wire_width": 6, "bus_width": 12, "priority": prio}
classes, patterns = [], []
for prio, (name, c) in enumerate(D.NET_CLASSES.items()):
    classes.append(cls(name, c['track'], c['clearance'], c['via'], c['drill'],
                       2147483647 if name == 'Default' else prio, c.get('diff_gap', 0.25)))
    patterns += [{"netclass": name, "pattern": n} for n in c['nets']]
pro = {
    "board": {"design_settings": {"rules": {"min_clearance": 0.1, "min_track_width": 0.1, "min_via_diameter": 0.45,
                                            "min_through_hole_diameter": 0.2, "min_hole_clearance": 0.18,
                                            "min_copper_edge_clearance": 0.3}}},
    "meta": {"filename": "fm_a7_board.kicad_pro", "version": 1},
    "net_settings": {"classes": classes,
                     "meta": {"version": 3}, "net_colors": None, "netclass_assignments": None,
                     "netclass_patterns": patterns},
    "pcbnew": {"last_paths": {}, "page_layout_descr_file": ""},
    "schematic": {"legacy_lib_dir": "", "legacy_lib_list": []},
    "sheets": [[root, ""]],
    "text_variables": {}}
json.dump(pro, open('fm_a7_board.kicad_pro', 'w'), indent=2)
print('wrote fm_a7_board.kicad_pro')
