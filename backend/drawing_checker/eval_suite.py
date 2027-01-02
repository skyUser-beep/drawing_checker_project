"""Generate a synthetic DXF suite with one known defect per case, for ``drawing_checker.evaluation``.

The drawings are SYNTHETIC. They prove that each check fires on its defect and stays quiet on a clean
drawing; they say nothing about accuracy on your real drawings. Add real, manually reviewed drawings to
the suite's ``cases.json`` (file, category, expected codes) to measure that.
"""
import json
import os

import ezdxf

SCORED_CODES = ["R001", "G001", "G002", "D001", "D002", "D003", "D004", "D005", "D006",
                "T001", "T002", "T003", "T004", "T005", "M001", "M002", "M003", "M004"]


def _plate(path, *, overall_x=True, overall_y=True, hole_dims=True, positions=True, deburr=True,
           extra_text=(), arc=False, angled=False, chain=None, drawn_holes=2, surface_finish=True):
    """Write a clean 100 x 60 mm plate with two holes, then apply the requested defect."""
    doc = ezdxf.new("R2010", setup=True)
    doc.units = 4
    doc.layers.add("OUTLINE")
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (100, 0), (100, 60), (0, 60)], close=True, dxfattribs={"layer": "OUTLINE"})
    centres = [(25, 30), (75, 30), (50, 15), (50, 45)][:drawn_holes]
    for c in centres:
        msp.add_circle(c, 5, dxfattribs={"layer": "OUTLINE"})
    if overall_x:
        msp.add_linear_dim(base=(0, -15), p1=(0, 0), p2=(100, 0)).render()
    if overall_y:
        msp.add_linear_dim(base=(115, 0), p1=(100, 0), p2=(100, 60), angle=90).render()
    if hole_dims:
        for i, c in enumerate(centres[:2]):
            msp.add_diameter_dim(center=c, radius=5, angle=45 + 90 * i).render()
    if positions:
        msp.add_linear_dim(base=(0, -30), p1=(25, 30), p2=(75, 30)).render()
        msp.add_linear_dim(base=(-15, 0), p1=(0, 0), p2=(0, 30), angle=90).render()
    if arc:
        msp.add_arc((8, 52), 8, 90, 180, dxfattribs={"layer": "OUTLINE"})
    if angled:
        msp.add_line((90, 0), (100, 10), dxfattribs={"layer": "OUTLINE"})
    if chain:
        values = chain
        x = 0
        for value, text in values:
            msp.add_linear_dim(base=(0, -45), p1=(x, 0), p2=(x + value, 0), text=text or "<>").render()
            x += value
    notes = ["DRG NO: DEMO-1", "REV: A", "SCALE: 1:1", "UNITS: mm", "MATERIAL: Mild Steel",
             "GENERAL TOLERANCE ISO 2768-m"]
    if surface_finish:
        notes.append("SURFACE FINISH Ra 3.2")
    if deburr:
        notes.append("DEBURR AND BREAK SHARP EDGES")
    notes += list(extra_text)
    for i, line in enumerate(notes):
        msp.add_text(line, height=3, dxfattribs={"insert": (0, -60 - i * 6)})
    doc.saveas(path)


# name -> (builder kwargs, expected scored codes)
CASES = {
    "clean": ({}, []),
    "no_overall_length": ({"overall_x": False}, ["D001"]),
    "no_overall_height": ({"overall_y": False}, ["D001"]),
    "arc_without_radius": ({"arc": True}, ["D002"]),
    "angled_edge_undimensioned": ({"angled": True}, ["D003"]),
    "chain_does_not_add_up": ({"chain": [(40, None), (30, "35"), (30, None)]}, ["D004", "G002"]),
    "hole_quantity_mismatch": ({"extra_text": ["4X %%c10 THRU"]}, ["D005"]),
    "hole_position_missing": ({"positions": False}, ["D006"]),
    "hole_diameter_missing": ({"hole_dims": False}, ["G001"]),
    "tolerance_sign_without_value": ({"extra_text": ["50 \u00b1"]}, ["T001"]),
    "tolerance_too_large": ({"extra_text": ["10 \u00b16"]}, ["T002", "T004"]),   # also looser than ISO 2768-m
    "tolerance_decimals_differ": ({"extra_text": ["25 +0.1 -0.05"]}, ["T003"]),
    "individual_looser_than_general": ({"extra_text": ["50 \u00b10.5"]}, ["T004"]),
    "conflicting_iso_classes": ({"extra_text": ["ISO 2768-c"]}, ["T005"]),
    "missing_deburr_note": ({"deburr": False}, ["M001"]),
    "bend_without_radius": ({"extra_text": ["BEND 90 DEG UP"]}, ["M002"]),
    "weld_without_specification": ({"extra_text": ["WELD ALL AROUND"]}, ["M003"]),
    "thread_without_class": ({"extra_text": ["M8 TAPPED 15 DEEP"]}, ["M004"]),
    "quantity_matches": ({"extra_text": ["2X %%c10 THRU"]}, []),
}


def make_suite(out_dir):
    """Write the DXF files and ``cases.json`` into ``out_dir`` and return the case list."""
    os.makedirs(out_dir, exist_ok=True)
    cases = []
    for name, (kwargs, expected) in CASES.items():
        filename = f"{name}.dxf"
        _plate(os.path.join(out_dir, filename), **kwargs)
        cases.append({"file": filename, "category": "bracket", "expected": expected, "note": name})
    suite = {"version": 1, "synthetic": True, "scored_codes": SCORED_CODES, "cases": cases}
    with open(os.path.join(out_dir, "cases.json"), "w", encoding="utf-8") as handle:
        json.dump(suite, handle, indent=2)
    return cases
