"""Hinge bushing generator: validation, compensation, coupon sets, fit evaluation.

Demonstration only. Not load rated. Standard library only.
"""
import argparse
import csv
import json
import math
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BANNER = "Hinge bushing generator. Demonstration only. Not load rated."
PRESET_FILE = "bushing_presets.json"

# key -> (min, max) for numeric keys
RANGES = {
    "pin_diameter": (2, 25),
    "knuckle_bore": (4, 40),
    "length": (4, 60),
    "flange_thickness": (0.8, 4),
    "tilt_deg": (0, 8),
    "fn": (24, 128),
    "line_width": (0.3, 0.8),
}
KEYS = ["pin_diameter", "knuckle_bore", "length", "flange_diameter", "flange_thickness",
        "tilt_deg", "pin_fit", "knuckle_fit", "material", "fn", "line_width"]
PIN_FITS = {"slip": 0.10, "running": 0.25, "loose": 0.40}
KNUCKLE_FITS = {"press": 0.10, "snug": 0.00}
PIN_FIT_RANGE = (-0.2, 1.0)
KNUCKLE_FIT_RANGE = (-0.5, 1.0)

DEFAULT_HOLE_STEPS = "-0.20:0.50:0.05"
DEFAULT_PEG_STEPS = "-0.10:0.20:0.05"
COUPON_FN = 48
HOLE_RANK = {"no_fit": 0, "tight": 1, "slip": 2, "loose": 3}


class Finding:
    def __init__(self, code, severity, message):
        self.code, self.severity, self.message = code, severity, message

    def __str__(self):
        return f"{self.code} {self.severity}: {self.message}"


def has_error(findings):
    return any(f.severity == "error" for f in findings)


# ---------- materials and files ----------

def load_materials(root=None):
    data = json.loads(((root or ROOT) / "materials.json").read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise UsageError(f"cannot read {path}: {err}")


class UsageError(Exception):
    pass


def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# ---------- validation ----------

def check_bushing(data, materials):
    """Return a list of findings for one bushing parameter dict."""
    out = []
    if not isinstance(data, dict):
        return [Finding("HBG003", "error", "file must hold a JSON object")]
    for k in data:
        if k not in KEYS:
            out.append(Finding("HBG001", "error", f"unknown key '{k}'"))
    for k in KEYS:
        if k not in data:
            out.append(Finding("HBG002", "error", f"missing key '{k}'"))
    for k in KEYS:
        if k not in data:
            continue
        v = data[k]
        if k in RANGES:
            _num(out, k, v, *RANGES[k])
            if k == "fn" and is_number(v) and v != int(v):
                out.append(Finding("HBG004", "error", "fn must be a whole number"))
        elif k == "pin_fit":
            _fit(out, k, v, PIN_FITS, PIN_FIT_RANGE)
        elif k == "knuckle_fit":
            _fit(out, k, v, KNUCKLE_FITS, KNUCKLE_FIT_RANGE)
        elif k == "material":
            if v not in materials:
                out.append(Finding("HBG005", "error", f"unknown material '{v}'"))
        elif k == "flange_diameter":
            if not is_number(v):
                out.append(Finding("HBG003", "error", "flange_diameter is not a number"))
            elif is_number(data.get("knuckle_bore")) and v != 0:
                kb = data["knuckle_bore"]
                if not kb + 2 <= v <= kb + 20:
                    out.append(Finding("HBG004", "error", f"flange_diameter {v} must be 0 or "
                                       f"{kb + 2:g}..{kb + 20:g}"))
            elif v < 0:
                out.append(Finding("HBG004", "error", "flange_diameter must not be negative"))
    if has_error(out):
        return out
    d = dims(data, materials[data["material"]])
    lw = data["line_width"]
    if d["d_t"] >= d["D_t"] - 2 * lw:
        out.append(Finding("HBG011", "error", "no wall left between bore and outer diameter"))
    elif d["w_min"] < 2 * lw:
        out.append(Finding("HBG010", "error", f"min wall {d['w_min']:.3f} is under two lines "
                           f"({2 * lw:.3f})"))
    fd = data["flange_diameter"]
    if fd > 0 and fd < d["D_t"] + 4 * lw:
        out.append(Finding("HBG012", "warning", "flange lip is under two lines wide"))
    if data["length"] / data["pin_diameter"] > 6:
        out.append(Finding("HBG013", "warning", "long thin bushing; the print may warp"))
    if data["tilt_deg"] > 0 and fd == 0:
        out.append(Finding("HBG014", "warning", "tilt without a flange; mark the tilt direction "
                           "by hand"))
    return out


def _num(out, k, v, lo, hi):
    if not is_number(v):
        out.append(Finding("HBG003", "error", f"{k} is not a number"))
    elif not lo <= v <= hi:
        out.append(Finding("HBG004", "error", f"{k} {v} is out of range {lo}..{hi}"))


def _fit(out, k, v, names, rng):
    if isinstance(v, str):
        if v not in names:
            out.append(Finding("HBG005", "error", f"unknown {k} name '{v}'"))
    else:
        _num(out, k, v, *rng)


# ---------- compensation and tilt ----------

def shrink_factors(mat):
    return 1 + mat["shrink_xy_pct"] / 100, 1 + mat["shrink_z_pct"] / 100


def poly_factor(fn):
    return 1 / math.cos(math.radians(180 / fn))


def fit_value(v, names):
    return names[v] if isinstance(v, str) else v


def hole_model(target, mat, fn):
    """Model hole diameter: offset first, then shrink, then polygon factor."""
    kxy, _ = shrink_factors(mat)
    return (target + mat["hole_offset"]) * kxy * poly_factor(fn)


def outer_model(target, mat):
    """Model outer diameter: offset first, then shrink. No polygon factor."""
    kxy, _ = shrink_factors(mat)
    return (target - mat["outer_offset"]) * kxy


def dims(data, mat):
    kxy, kz = shrink_factors(mat)
    d_t = data["pin_diameter"] + fit_value(data["pin_fit"], PIN_FITS)
    D_t = data["knuckle_bore"] + fit_value(data["knuckle_fit"], KNUCKLE_FITS)
    tilt = data["tilt_deg"]
    e = data["length"] / 2 * math.tan(math.radians(tilt))
    w_min = D_t / 2 - e - (d_t / 2) / math.cos(math.radians(tilt))
    return {
        "d_t": d_t, "D_t": D_t,
        "d_m": hole_model(d_t, mat, data["fn"]),
        "D_m": outer_model(D_t, mat),
        "F_m": data["flange_diameter"] * kxy,
        "L_m": data["length"] * kz,
        "T_m": data["flange_thickness"] * kz,
        "e": e, "w_min": w_min,
    }


def compute_line(name, data, d):
    return (f"{name}  bore {d['d_t']:.3f} -> {d['d_m']:.3f}  OD {d['D_t']:.3f} -> {d['D_m']:.3f}"
            f"  L {data['length']:.3f} -> {d['L_m']:.3f}  tilt {data['tilt_deg']:.1f}"
            f"  min wall {d['w_min']:.3f}")


def expected_bbox(d):
    return max(d["F_m"], d["D_m"]), d["L_m"]


# ---------- coupon and fit ----------

def parse_steps(text):
    """Parse 'start:stop:step' (inclusive) into a list of floats, exact to 0.001."""
    try:
        a, b, s = (round(float(x) * 1000) for x in text.split(":"))
    except ValueError:
        raise UsageError(f"bad step range '{text}', use start:stop:step")
    if s <= 0 or b < a:
        raise UsageError(f"bad step range '{text}'")
    return [(a + i * s) / 1000 for i in range((b - a) // s + 1)]


def coupon_params(mat, pin, knuckle, hole_steps, peg_steps):
    holes = [hole_model(pin + s, mat, COUPON_FN) for s in hole_steps]
    pegs = [outer_model(knuckle + s, mat) for s in peg_steps]
    vec = lambda xs: "[" + ", ".join(f"{x:.4f}" for x in xs) + "]"
    return {"fileFormatVersion": "1", "parameterSets": {"coupon": {
        "hole_d": vec(holes), "peg_d": vec(pegs), "hole_depth": "6", "peg_h": "6",
        "gap": "3", "engrave": "0.4"}}}, holes, pegs


def read_results(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as fh:
        rd = csv.DictReader(fh)
        if rd.fieldnames is None or [f.strip() for f in rd.fieldnames] != ["kind", "step_mm", "result"]:
            raise UsageError("results file needs the header kind,step_mm,result")
        for r in rd:
            kind, res = r["kind"].strip(), r["result"].strip()
            if kind not in ("hole", "peg") or res not in HOLE_RANK:
                raise UsageError(f"bad row: {dict(r)}")
            try:
                step = round(float(r["step_mm"]) * 1000)
            except ValueError:
                raise UsageError(f"bad step in row: {dict(r)}")
            rows.append((kind, step, res))
    return rows


def evaluate_fit(rows):
    """Return (findings, clearance, interference) from graded coupon rows."""
    valid = {"hole": {round(s * 1000) for s in parse_steps(DEFAULT_HOLE_STEPS)},
             "peg": {round(s * 1000) for s in parse_steps(DEFAULT_PEG_STEPS)}}
    findings, seen, graded = [], set(), {"hole": {}, "peg": {}}
    for kind, step, res in rows:
        if step not in valid[kind]:
            findings.append(Finding("FIT003", "error", f"{kind} step {step / 1000:.2f} is not in "
                                    "the coupon step list"))
        elif (kind, step) in seen:
            findings.append(Finding("FIT003", "error", f"duplicate {kind} step {step / 1000:.2f}"))
        else:
            seen.add((kind, step))
            graded[kind][step] = res
    for kind in ("hole", "peg"):
        ranks = [(s, HOLE_RANK[r] if kind == "hole" else 3 - HOLE_RANK[r])
                 for s, r in sorted(graded[kind].items())]
        for (s1, r1), (s2, r2) in zip(ranks, ranks[1:]):
            if r2 < r1:
                findings.append(Finding("FIT001", "warning", f"{kind} results are not monotonic "
                                        f"between {s1 / 1000:.2f} and {s2 / 1000:.2f}"))
                break
    slips = [s for s, r in graded["hole"].items() if r == "slip"]
    tights = [s for s, r in graded["peg"].items() if r == "tight"]
    if not slips:
        findings.append(Finding("FIT002", "error", "no hole step graded slip"))
    if not tights:
        findings.append(Finding("FIT002", "error", "no peg step graded tight"))
    clearance = min(slips) / 1000 if slips else None
    interference = max(tights) / 1000 if tights else None
    return findings, clearance, interference


# ---------- STL checks ----------

def read_stl(path):
    """Return (bbox_min, bbox_max, signed volume) of an ASCII or binary STL."""
    raw = Path(path).read_bytes()
    tris = []
    n = struct.unpack("<I", raw[80:84])[0] if len(raw) >= 84 else -1
    if len(raw) == 84 + 50 * n and n >= 0:
        for i in range(n):
            v = struct.unpack_from("<12f", raw, 84 + 50 * i)
            tris.append((v[3:6], v[6:9], v[9:12]))
    else:
        pts = []
        for line in raw.decode("ascii", "replace").splitlines():
            p = line.split()
            if p and p[0] == "vertex":
                pts.append(tuple(float(x) for x in p[1:4]))
        tris = [tuple(pts[i:i + 3]) for i in range(0, len(pts) - 2, 3)]
    if not tris:
        raise ValueError("no triangles")
    vol = 0.0
    for a, b, c in tris:
        vol += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0])
                + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6
    allv = [v for t in tris for v in t]
    lo = tuple(min(v[i] for v in allv) for i in range(3))
    hi = tuple(max(v[i] for v in allv) for i in range(3))
    return lo, hi, vol


def check_stl(path, exp_xy, exp_z, tol=0.3):
    """Return a list of problems; an empty list means the STL passes."""
    try:
        lo, hi, vol = read_stl(path)
    except (OSError, ValueError, struct.error) as err:
        return [f"{path}: cannot read STL ({err})"]
    out = []
    size = [hi[i] - lo[i] for i in range(3)]
    for axis, got, want in (("X", size[0], exp_xy), ("Y", size[1], exp_xy), ("Z", size[2], exp_z)):
        if abs(got - want) > tol:
            out.append(f"{path}: {axis} size {got:.3f} differs from {want:.3f} by more than {tol}")
    if vol <= 0:
        out.append(f"{path}: volume {vol:.3f} is not positive")
    return out


def check_png(path):
    try:
        return Path(path).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    except OSError:
        return False


# ---------- presets ----------

def load_presets(root):
    pdir = root / "presets"
    return {p.stem: load_json(p) for p in sorted(pdir.glob("*.json")) if p.name != PRESET_FILE}


def preset_set(data, mat):
    d = dims(data, mat)
    s = lambda x: f"{x:.4f}".rstrip("0").rstrip(".")
    return {"bore_d": s(d["d_m"]), "outer_d": s(d["D_m"]), "length": s(d["L_m"]),
            "flange_d": s(d["F_m"]), "flange_t": s(d["T_m"]), "tilt_deg": s(data["tilt_deg"]),
            "fn": str(int(data["fn"]))}


def cmd_presets(root=ROOT):
    mats = load_materials(root)
    presets = load_presets(root)
    bad = False
    for name, data in presets.items():
        fs = check_bushing(data, mats)
        for f in fs:
            print(f"{name}: {f}")
        bad = bad or has_error(fs)
    if bad or not presets:
        print("Presets are not valid; file not written.", file=sys.stderr)
        return 1
    sets = {n: preset_set(d, mats[d["material"]]) for n, d in presets.items()}
    out = {"fileFormatVersion": "1", "parameterSets": sets}
    write_json(root / "presets" / PRESET_FILE, out)
    print(BANNER)
    print(f"Wrote presets/{PRESET_FILE} ({len(sets)} synthetic presets, all valid)")
    return 0


def write_json(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, indent=2)
        fh.write("\n")


# ---------- render ----------

def find_openscad():
    exe = shutil.which("openscad")
    if exe:
        return exe
    for p in ("C:/Program Files/OpenSCAD/openscad.exe", "C:/Program Files (x86)/OpenSCAD/openscad.exe"):
        if Path(p).exists():
            return p
    return None


def cmd_render(only=None, root=ROOT):
    mats = load_materials(root)
    presets = load_presets(root)
    if only is not None and only not in presets:
        print(f"unknown preset '{only}'", file=sys.stderr)
        return 2
    rc = cmd_presets(root)
    if rc:
        return rc
    exe = find_openscad()
    if not exe:
        print("OpenSCAD not found. Install it (https://openscad.org, version 2021.01 or newer) "
              "and run this command again.")
        return 0
    out_dir = root / "out"
    out_dir.mkdir(exist_ok=True)
    pfile = str(root / "presets" / PRESET_FILE)
    problems = []
    for name, data in presets.items():
        if only and name != only:
            continue
        mat = mats[data["material"]]
        d = dims(data, mat)
        stl, png = out_dir / f"{name}.stl", out_dir / f"{name}_iso.png"
        cj = out_dir / f"coupon_{name}.json"
        cstl = out_dir / f"coupon_{name}.stl"
        params, _, _ = coupon_params(mat, data["pin_diameter"], data["knuckle_bore"],
                                     parse_steps(DEFAULT_HOLE_STEPS), parse_steps(DEFAULT_PEG_STEPS))
        write_json(cj, params)
        runs = [
            [exe, "-p", pfile, "-P", name, "-o", str(stl), str(root / "bushing.scad")],
            [exe, "-p", pfile, "-P", name, "-o", str(png), "--imgsize=800,600", "--autocenter",
             "--viewall", "--camera=0,0,0,55,0,25,100", str(root / "bushing.scad")],
            [exe, "-p", str(cj), "-P", "coupon", "-o", str(cstl), str(root / "coupon.scad")],
        ]
        for cmd in runs:
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                problems.append(f"{name}: OpenSCAD failed: {r.stderr.strip()[-300:]}")
        xy, z = expected_bbox(d)
        if stl.exists():
            problems += check_stl(stl, xy, z)
        if cstl.exists() and read_stl(cstl)[2] <= 0:
            problems.append(f"{cstl}: volume is not positive")
        if not check_png(png):
            problems.append(f"{png}: not a valid PNG")
        print(f"rendered {name}")
    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0


# ---------- command line ----------

def report(findings, prefix=""):
    for f in findings:
        print(prefix + str(f))


def build_parser():
    ap = argparse.ArgumentParser(prog="hbg.py", description=BANNER)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").add_argument("file")
    c = sub.add_parser("compute")
    c.add_argument("file")
    c.add_argument("--format", choices=["text", "json"], default="text")
    p = sub.add_parser("coupon")
    p.add_argument("--material", required=True)
    p.add_argument("--pin", type=float, required=True)
    p.add_argument("--knuckle", type=float, required=True)
    p.add_argument("--hole-steps", default=DEFAULT_HOLE_STEPS)
    p.add_argument("--peg-steps", default=DEFAULT_PEG_STEPS)
    p.add_argument("--out", default="coupon.json")
    f = sub.add_parser("fit")
    f.add_argument("results")
    f.add_argument("--material")
    sub.add_parser("presets")
    r = sub.add_parser("render")
    r.add_argument("--only")
    return ap


def main(argv=None, root=ROOT):
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2
    try:
        return dispatch(args, root)
    except UsageError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2


def dispatch(args, root):
    mats = load_materials(root)
    if args.cmd in ("check", "compute"):
        data = load_json(args.file)
        fs = check_bushing(data, mats)
        if args.cmd == "check":
            report(fs) if fs else print("OK")
            return 1 if has_error(fs) else 0
        if has_error(fs):
            for f in fs:
                print(f, file=sys.stderr)
            return 1
        for f in fs:
            print(f, file=sys.stderr)
        d = dims(data, mats[data["material"]])
        name = Path(args.file).stem
        if args.format == "json":
            print(json.dumps({"name": name, **{k: round(v, 4) for k, v in d.items()}}, indent=2))
        else:
            print(compute_line(name, data, d))
        return 0
    if args.cmd == "coupon":
        if args.material not in mats:
            raise UsageError(f"unknown material '{args.material}'")
        for label, v, (lo, hi) in (("pin", args.pin, RANGES["pin_diameter"]),
                                   ("knuckle", args.knuckle, RANGES["knuckle_bore"])):
            if not lo <= v <= hi:
                raise UsageError(f"--{label} {v} is out of range {lo}..{hi}")
        hs, ps = parse_steps(args.hole_steps), parse_steps(args.peg_steps)
        params, holes, pegs = coupon_params(mats[args.material], args.pin, args.knuckle, hs, ps)
        write_json(args.out, params)
        print("idx  kind  step_mm  target_mm  model_mm")
        for i, (s, m) in enumerate(zip(hs, holes)):
            print(f"{i:>3}  hole  {s:+.2f}    {args.pin + s:8.3f}   {m:8.3f}")
        for i, (s, m) in enumerate(zip(ps, pegs)):
            print(f"{i:>3}  peg   {s:+.2f}    {args.knuckle + s:8.3f}   {m:8.3f}")
        print(f"Wrote {args.out}")
        return 0
    if args.cmd == "fit":
        if args.material is not None and args.material not in mats:
            raise UsageError(f"unknown material '{args.material}'")
        try:
            rows = read_results(args.results)
        except OSError as err:
            raise UsageError(f"cannot read {args.results}: {err}")
        fs, clr, itf = evaluate_fit(rows)
        report(fs)
        if has_error(fs):
            return 1
        tag = f" for {args.material}" if args.material else ""
        print(f"Coupon results{tag}: pin clearance {clr:.2f} mm (pin_fit {clr:.2f}), "
              f"knuckle interference {itf:.2f} mm (knuckle_fit {itf:.2f})")
        return 0
    if args.cmd == "presets":
        return cmd_presets(root)
    return cmd_render(args.only, root)


if __name__ == "__main__":
    sys.exit(main())
