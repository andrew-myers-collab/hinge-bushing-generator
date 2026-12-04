"""Write the synthetic presets, materials file, and samples. Standard library only.

Usage: python tools/gen_samples.py [OUTDIR]   (default: the project root)
"""
import json
import sys
from pathlib import Path

MATERIALS = {
    "_note": "Demo defaults, not measured data. Replace them with your own coupon results.",
    "PLA": {"shrink_xy_pct": 0.2, "shrink_z_pct": 0.1, "hole_offset": 0.15, "outer_offset": 0.05},
    "PETG": {"shrink_xy_pct": 0.3, "shrink_z_pct": 0.2, "hole_offset": 0.20, "outer_offset": 0.05},
    "ABS": {"shrink_xy_pct": 0.7, "shrink_z_pct": 0.4, "hole_offset": 0.20, "outer_offset": 0.05},
    "ASA": {"shrink_xy_pct": 0.6, "shrink_z_pct": 0.4, "hole_offset": 0.20, "outer_offset": 0.05},
    "PA12": {"shrink_xy_pct": 1.2, "shrink_z_pct": 0.6, "hole_offset": 0.25, "outer_offset": 0.05},
}


def bushing(pin, knuckle, length, flange, flange_t, tilt, pin_fit, knuckle_fit, material,
            fn=48, line_width=0.45):
    return {"pin_diameter": pin, "knuckle_bore": knuckle, "length": length,
            "flange_diameter": flange, "flange_thickness": flange_t, "tilt_deg": tilt,
            "pin_fit": pin_fit, "knuckle_fit": knuckle_fit, "material": material,
            "fn": fn, "line_width": line_width}


REF = bushing(6.0, 10.0, 20, 14, 1.5, 2.0, "running", "press", "PLA")

PRESETS = {
    "HB-PLA-6": REF,
    "HB-PETG-8": bushing(8.0, 12.0, 24, 17, 1.5, 0.0, "running", "press", "PETG"),
    "HB-ABS-5": bushing(5.0, 8.0, 16, 0, 1.0, 0.0, "running", "press", "ABS"),
    "HB-ASA-10": bushing(10.0, 16.0, 24, 22, 2.0, 4.0, "running", "press", "ASA"),
    "HB-PA12-6": bushing(6.0, 10.0, 20, 14, 1.5, 0.0, "loose", "press", "PA12"),
}

# One defect each; the rest follows the reference bushing.
INVALID = {
    "HBG010": dict(REF, length=34, tilt_deg=8.0),
    "HBG011": dict(REF, pin_diameter=9.0, tilt_deg=0.0),
    "HBG012": dict(REF, flange_diameter=12, line_width=0.6),
    "HBG013": dict(REF, length=40, tilt_deg=0.0),
    "HBG014": dict(REF, flange_diameter=0),
}


def steps(a, b, s):
    return [(a + i * s) / 1000 for i in range((b - a) // s + 1)]


HOLES = steps(-200, 500, 50)
PEGS = steps(-100, 200, 50)


def grade_hole(s):
    return "tight" if s <= 0.10 else ("slip" if s <= 0.30 else "loose")


def grade_peg(s):
    return "slip" if s <= 0.0 else ("tight" if s <= 0.10 else "no_fit")


def csv_text(rows):
    return "kind,step_mm,result\n" + "".join(f"{k},{s:.2f},{r}\n" for k, s, r in rows)


def ok_rows():
    return [("hole", s, grade_hole(s)) for s in HOLES] + [("peg", s, grade_peg(s)) for s in PEGS]


def bad_rows():
    out = []
    for k, s, r in ok_rows():
        if k == "hole" and s == 0.15:
            r = "tight"          # FIT001: tighter than the smaller step 0.10 graded slip
        if k == "hole" and s == 0.10:
            r = "slip"
        out.append((k, s, r))
    out.append(("hole", 0.12, "slip"))      # FIT003: step not in the list
    out.append(("peg", 0.05, "tight"))      # FIT003: duplicate step
    return out


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8", newline="\n")


def write_all(root):
    dump(root / "materials.json", MATERIALS)
    for name, data in PRESETS.items():
        dump(root / "presets" / f"{name}.json", data)
    for code, data in INVALID.items():
        dump(root / "samples" / "invalid" / f"{code}.json", data)
    dump(root / "samples" / "my_bushing.json", REF)
    for name, rows in (("coupon_results_ok.csv", ok_rows()), ("coupon_results_bad.csv", bad_rows())):
        (root / "samples" / name).write_text(csv_text(rows), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    write_all(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
