import contextlib
import io
import json
import math
import struct
import tempfile
import unittest
from pathlib import Path

import hbg
from tools import gen_samples

ROOT = Path(__file__).resolve().parent.parent
MATS = hbg.load_materials(ROOT)
REF = json.loads((ROOT / "presets" / "HB-PLA-6.json").read_text(encoding="utf-8"))
PLA = MATS["PLA"]


def run(*argv, root=ROOT):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = hbg.main(list(argv), root=root)
    return rc, out.getvalue(), err.getvalue()


def ids(findings):
    return sorted(f.code for f in findings)


def cube_stl_ascii(path, size=(2.0, 3.0, 4.0)):
    x, y, z = size
    v = [(0, 0, 0), (x, 0, 0), (x, y, 0), (0, y, 0), (0, 0, z), (x, 0, z), (x, y, z), (0, y, z)]
    faces = [(0, 3, 2), (0, 2, 1), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return v, faces


def write_ascii(path, size):
    v, faces = cube_stl_ascii(path, size)
    lines = ["solid t"]
    for f in faces:
        lines.append("facet normal 0 0 0\n outer loop")
        lines += [f"  vertex {v[i][0]} {v[i][1]} {v[i][2]}" for i in f]
        lines.append(" endloop\nendfacet")
    lines.append("endsolid t")
    Path(path).write_text("\n".join(lines), encoding="ascii")


def write_binary(path, size):
    v, faces = cube_stl_ascii(path, size)
    data = b"\0" * 80 + struct.pack("<I", len(faces))
    for f in faces:
        data += struct.pack("<12fH", 0, 0, 0, *[c for i in f for c in v[i]], 0)
    Path(path).write_bytes(data)


class Validation(unittest.TestCase):
    def test_hbg001_unknown_key(self):
        self.assertEqual(ids(hbg.check_bushing(dict(REF, colour=1), MATS)), ["HBG001"])

    def test_hbg002_missing_key(self):
        d = dict(REF)
        del d["length"]
        self.assertEqual(ids(hbg.check_bushing(d, MATS)), ["HBG002"])

    def test_hbg003_not_a_number(self):
        self.assertEqual(ids(hbg.check_bushing(dict(REF, length="20"), MATS)), ["HBG003"])
        self.assertEqual(ids(hbg.check_bushing(dict(REF, fn=True), MATS)), ["HBG003"])

    def test_hbg004_out_of_range(self):
        self.assertEqual(ids(hbg.check_bushing(dict(REF, tilt_deg=9), MATS)), ["HBG004"])
        self.assertEqual(ids(hbg.check_bushing(dict(REF, flange_diameter=11), MATS)), ["HBG004"])

    def test_hbg005_unknown_name(self):
        self.assertEqual(ids(hbg.check_bushing(dict(REF, pin_fit="sloppy"), MATS)), ["HBG005"])
        self.assertEqual(ids(hbg.check_bushing(dict(REF, material="WOOD"), MATS)), ["HBG005"])

    def test_invalid_samples_give_exactly_their_id(self):
        files = sorted((ROOT / "samples" / "invalid").glob("HBG*.json"))
        self.assertEqual(len(files), 5)
        for f in files:
            data = json.loads(f.read_text(encoding="utf-8"))
            self.assertEqual(ids(hbg.check_bushing(data, MATS)), [f.stem], f.name)

    def test_severities(self):
        for code, sev in (("HBG010", "error"), ("HBG011", "error"), ("HBG012", "warning"),
                          ("HBG013", "warning"), ("HBG014", "warning")):
            data = json.loads((ROOT / "samples" / "invalid" / f"{code}.json").read_text())
            self.assertEqual(hbg.check_bushing(data, MATS)[0].severity, sev)

    def test_all_presets_valid(self):
        presets = hbg.load_presets(ROOT)
        self.assertEqual(len(presets), 5)
        for name, data in presets.items():
            self.assertEqual(hbg.check_bushing(data, MATS), [], name)

    def test_example_file_valid(self):
        data = json.loads((ROOT / "samples" / "my_bushing.json").read_text())
        self.assertEqual(hbg.check_bushing(data, MATS), [])

    def test_check_command_ok(self):
        rc, out, _ = run("check", str(ROOT / "presets" / "HB-PLA-6.json"))
        self.assertEqual((rc, out.strip()), (0, "OK"))


class Compensation(unittest.TestCase):
    def setUp(self):
        self.d = hbg.dims(REF, PLA)

    def test_reference_bore(self):
        self.assertAlmostEqual(self.d["d_t"], 6.25, 3)
        self.assertAlmostEqual(self.d["d_m"], 6.427, 3)

    def test_reference_outer(self):
        self.assertAlmostEqual(self.d["D_t"], 10.1, 3)
        self.assertAlmostEqual(self.d["D_m"], 10.070, 3)

    def test_reference_length_and_flange(self):
        self.assertAlmostEqual(self.d["L_m"], 20.020, 3)
        self.assertAlmostEqual(self.d["F_m"], 14.028, 3)
        self.assertAlmostEqual(self.d["T_m"], 1.5 * 1.001, 3)

    def test_order_of_operations(self):
        # offset first, then shrink: (6.25 + 0.15) * 1.002, not 6.25 * 1.002 + 0.15
        kxy = 1.002
        wrong = 6.25 * kxy + 0.15
        right = (6.25 + 0.15) * kxy
        self.assertGreater(abs(wrong - right), 1e-4)
        self.assertAlmostEqual(hbg.hole_model(6.25, PLA, 24) * math.cos(math.radians(7.5)), right, 6)
        self.assertAlmostEqual(hbg.outer_model(10.1, PLA), (10.1 - 0.05) * kxy, 6)

    def test_polygon_factor_fn24(self):
        self.assertAlmostEqual(hbg.poly_factor(24), 1 / math.cos(math.pi / 24), 9)
        self.assertAlmostEqual(hbg.poly_factor(24), 1.00863, 4)

    def test_polygon_factor_fn128(self):
        self.assertAlmostEqual(hbg.poly_factor(128), 1.000301, 5)

    def test_named_equals_numeric_fit(self):
        a = hbg.dims(dict(REF, pin_fit="slip", knuckle_fit="snug"), PLA)
        b = hbg.dims(dict(REF, pin_fit=0.10, knuckle_fit=0.0), PLA)
        self.assertEqual(a, b)

    def test_outer_has_no_polygon_factor(self):
        a = hbg.dims(dict(REF, fn=24), PLA)["D_m"]
        b = hbg.dims(dict(REF, fn=128), PLA)["D_m"]
        self.assertEqual(a, b)

    def test_zero_shrink_gives_target(self):
        mat = {"shrink_xy_pct": 0, "shrink_z_pct": 0, "hole_offset": 0, "outer_offset": 0}
        d = hbg.dims(dict(REF, fn=128), mat)
        self.assertAlmostEqual(d["D_m"], d["D_t"], 9)
        self.assertAlmostEqual(d["L_m"], 20.0, 9)
        self.assertAlmostEqual(d["d_m"], d["d_t"] * hbg.poly_factor(128), 9)

    def test_compute_line_exact(self):
        rc, out, _ = run("compute", str(ROOT / "presets" / "HB-PLA-6.json"))
        self.assertEqual(rc, 0)
        self.assertEqual(out, "HB-PLA-6  bore 6.250 -> 6.427  OD 10.100 -> 10.070  L 20.000 -> 20.020"
                              "  tilt 2.0  min wall 1.574\n")

    def test_compute_json(self):
        rc, out, _ = run("compute", str(ROOT / "presets" / "HB-PLA-6.json"), "--format", "json")
        self.assertEqual(rc, 0)
        self.assertAlmostEqual(json.loads(out)["d_m"], 6.4265, 3)


class Tilt(unittest.TestCase):
    def test_reference_offset_and_wall(self):
        d = hbg.dims(REF, PLA)
        self.assertAlmostEqual(d["e"], 0.349, 3)
        self.assertAlmostEqual(d["w_min"], 1.574, 3)

    def test_zero_tilt_wall(self):
        d = hbg.dims(dict(REF, tilt_deg=0), PLA)
        self.assertAlmostEqual(d["e"], 0, 9)
        self.assertAlmostEqual(d["w_min"], d["D_t"] / 2 - d["d_t"] / 2, 9)

    def test_hbg010_boundary(self):
        w = hbg.dims(REF, PLA)["w_min"]
        under = dict(REF, line_width=round(w / 2 + 0.001, 4))
        over = dict(REF, line_width=round(w / 2 - 0.001, 4))
        self.assertIn("HBG010", ids(hbg.check_bushing(under, MATS)))
        self.assertNotIn("HBG010", ids(hbg.check_bushing(over, MATS)))

    def test_hbg011_hides_hbg010(self):
        d = json.loads((ROOT / "samples" / "invalid" / "HBG011.json").read_text())
        self.assertEqual(ids(hbg.check_bushing(d, MATS)), ["HBG011"])


class CouponAndFit(unittest.TestCase):
    def test_step_list_parse(self):
        self.assertEqual(hbg.parse_steps("0:0.2:0.1"), [0.0, 0.1, 0.2])
        self.assertEqual(hbg.parse_steps("-0.1:0.1:0.05")[0], -0.1)
        with self.assertRaises(hbg.UsageError):
            hbg.parse_steps("1:0:0.1")

    def test_default_counts(self):
        self.assertEqual(len(hbg.parse_steps(hbg.DEFAULT_HOLE_STEPS)), 15)
        self.assertEqual(len(hbg.parse_steps(hbg.DEFAULT_PEG_STEPS)), 7)

    def test_coupon_json_keys(self):
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / "c.json"
            rc, stdout, _ = run("coupon", "--material", "PLA", "--pin", "6.0", "--knuckle", "10.0",
                                "--out", str(out))
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text())
        self.assertEqual(data["fileFormatVersion"], "1")
        self.assertEqual(sorted(data["parameterSets"]["coupon"]),
                         ["engrave", "gap", "hole_d", "hole_depth", "peg_d", "peg_h"])
        self.assertEqual(len(json.loads(data["parameterSets"]["coupon"]["hole_d"])), 15)
        self.assertEqual(len(json.loads(data["parameterSets"]["coupon"]["peg_d"])), 7)
        self.assertEqual(stdout.count("  hole  "), 15)
        self.assertEqual(stdout.count("  peg   "), 7)

    def test_coupon_zero_step_matches_bushing_formula(self):
        _, holes, pegs = hbg.coupon_params(PLA, 6.0, 10.0, [0.0], [0.0])
        self.assertAlmostEqual(holes[0], hbg.hole_model(6.0, PLA, hbg.COUPON_FN), 9)
        self.assertAlmostEqual(pegs[0], 10.0 * 1.002 - 0.05 * 1.002, 9)

    def test_fit_on_ok_sample(self):
        rc, out, _ = run("fit", str(ROOT / "samples" / "coupon_results_ok.csv"))
        self.assertEqual(rc, 0)
        self.assertEqual(out, "Coupon results: pin clearance 0.15 mm (pin_fit 0.15), "
                              "knuckle interference 0.10 mm (knuckle_fit 0.10)\n")

    def test_fit001_not_monotonic(self):
        rows = hbg.read_results(ROOT / "samples" / "coupon_results_bad.csv")
        self.assertIn("FIT001", ids(hbg.evaluate_fit(rows)[0]))

    def test_fit001_peg_direction(self):
        rows = [("hole", 150, "slip"), ("peg", 50, "tight"), ("peg", 100, "slip")]
        self.assertIn("FIT001", ids(hbg.evaluate_fit(rows)[0]))

    def test_fit002_no_slip_or_tight(self):
        f, c, i = hbg.evaluate_fit([("hole", 0, "tight"), ("peg", 0, "slip")])
        self.assertEqual(ids(f), ["FIT002", "FIT002"])
        self.assertEqual((c, i), (None, None))

    def test_fit003_unknown_and_duplicate(self):
        rows = [("hole", 150, "slip"), ("peg", 50, "tight"), ("hole", 120, "slip"), ("peg", 50, "tight")]
        self.assertEqual(ids(hbg.evaluate_fit(rows)[0]), ["FIT003", "FIT003"])

    def test_bad_sample_ids(self):
        rows = hbg.read_results(ROOT / "samples" / "coupon_results_bad.csv")
        self.assertEqual(sorted(set(ids(hbg.evaluate_fit(rows)[0]))), ["FIT001", "FIT003"])

    def test_fit_error_exit_code(self):
        rc, _, _ = run("fit", str(ROOT / "samples" / "coupon_results_bad.csv"))
        self.assertEqual(rc, 1)


class FilesAndCli(unittest.TestCase):
    def test_preset_file_format_1(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            gen_samples.write_all(root)
            rc, out, _ = run("presets", root=root)
            self.assertEqual(rc, 0)
            data = json.loads((root / "presets" / "bushing_presets.json").read_text())
        self.assertIn("Not load rated", out)
        self.assertEqual(data["fileFormatVersion"], "1")
        self.assertEqual(len(data["parameterSets"]), 5)
        ref = data["parameterSets"]["HB-PLA-6"]
        self.assertEqual(sorted(ref), ["bore_d", "flange_d", "flange_t", "fn", "length", "outer_d", "tilt_deg"])
        self.assertTrue(all(isinstance(v, str) for v in ref.values()))
        self.assertAlmostEqual(float(ref["bore_d"]), 6.4265, 3)

    def test_committed_preset_file_current(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            gen_samples.write_all(root)
            run("presets", root=root)
            new = (root / "presets" / "bushing_presets.json").read_text()
        old = (ROOT / "presets" / "bushing_presets.json").read_text()
        self.assertEqual(old, new)

    def test_generator_matches_committed_samples(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            gen_samples.write_all(root)
            for rel in ("materials.json", "samples/coupon_results_ok.csv",
                        "samples/coupon_results_bad.csv", "presets/HB-ASA-10.json",
                        "samples/invalid/HBG010.json"):
                self.assertEqual((root / rel).read_text(), (ROOT / rel).read_text(), rel)

    def test_stl_ascii_and_binary_read(self):
        with tempfile.TemporaryDirectory() as t:
            a, b = Path(t) / "a.stl", Path(t) / "b.stl"
            write_ascii(a, (2, 3, 4))
            write_binary(b, (2, 3, 4))
            for p in (a, b):
                lo, hi, vol = hbg.read_stl(p)
                self.assertEqual((lo, hi), ((0, 0, 0), (2, 3, 4)))
                self.assertAlmostEqual(vol, 24, 4)

    def test_bbox_pass_and_fail(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "a.stl"
            write_ascii(p, (10, 10, 20))
            self.assertEqual(hbg.check_stl(p, 10.1, 20.2), [])
            self.assertEqual(len(hbg.check_stl(p, 12, 20)), 2)  # X and Y
            self.assertEqual(len(hbg.check_stl(p, 10, 21)), 1)  # Z
            self.assertEqual(len(hbg.check_stl(p, 10, 20, tol=0.3)), 0)

    def test_stl_negative_volume_fails(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "rev.stl"
            v, faces = cube_stl_ascii(p, (10, 10, 20))
            lines = ["solid t"]
            for f in faces:  # reversed winding gives a negative volume
                lines.append("facet normal 0 0 0\n outer loop")
                lines += [f"  vertex {v[i][0]} {v[i][1]} {v[i][2]}" for i in reversed(f)]
                lines.append(" endloop\nendfacet")
            p.write_text("\n".join(lines))
            self.assertTrue(any("volume" in m for m in hbg.check_stl(p, 10, 20)))

    def test_png_check(self):
        with tempfile.TemporaryDirectory() as t:
            good, bad = Path(t) / "g.png", Path(t) / "b.png"
            good.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x")
            bad.write_bytes(b"GIF89a")
            self.assertTrue(hbg.check_png(good))
            self.assertFalse(hbg.check_png(bad))
            self.assertFalse(hbg.check_png(Path(t) / "none.png"))

    def test_exit_0_ok_and_warnings_only(self):
        self.assertEqual(run("check", str(ROOT / "samples" / "invalid" / "HBG013.json"))[0], 0)
        self.assertEqual(run("check", str(ROOT / "presets" / "HB-PLA-6.json"))[0], 0)

    def test_exit_1_on_error(self):
        self.assertEqual(run("check", str(ROOT / "samples" / "invalid" / "HBG010.json"))[0], 1)
        self.assertEqual(run("compute", str(ROOT / "samples" / "invalid" / "HBG010.json"))[0], 1)

    def test_exit_2_usage(self):
        self.assertEqual(run("bogus")[0], 2)
        self.assertEqual(run("render", "--only", "NOPE")[0], 2)
        self.assertEqual(run("coupon", "--material", "WOOD", "--pin", "6", "--knuckle", "10")[0], 2)
        self.assertEqual(run("fit", str(ROOT / "samples" / "coupon_results_ok.csv"), "--material", "X")[0], 2)
        self.assertEqual(run("check", "no_such_file.json")[0], 2)

    def test_render_without_openscad_exits_0(self):
        real = hbg.find_openscad
        hbg.find_openscad = lambda: None
        try:
            with tempfile.TemporaryDirectory() as t:
                root = Path(t)
                gen_samples.write_all(root)
                rc, out, _ = run("render", root=root)
        finally:
            hbg.find_openscad = real
        self.assertEqual(rc, 0)
        self.assertIn("OpenSCAD not found", out)

    def test_no_forbidden_words(self):
        outputs = [run("check", str(ROOT / "presets" / "HB-PLA-6.json"))[1],
                   run("compute", str(ROOT / "presets" / "HB-PLA-6.json"))[1],
                   run("fit", str(ROOT / "samples" / "coupon_results_ok.csv"))[1],
                   run("coupon", "--material", "PLA", "--pin", "6", "--knuckle", "10",
                       "--out", str(Path(tempfile.gettempdir()) / "hbg_t.json"))[1],
                   run("--help")[1]]
        for name in ("README.md", "hbg.py", "bushing.scad", "coupon.scad", "materials.json"):
            outputs.append((ROOT / name).read_text(encoding="utf-8"))
        for text in outputs:
            low = text.lower()
            for word in ("rated for", "safe", "certified"):
                self.assertNotIn(word, low)

    def test_readme_starts_with_caution(self):
        first = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()[0]
        self.assertTrue(first.startswith("CAUTION: Do not use a printed bushing where a failure can "
                                         "drop a door, gate, or lid onto a person."))


if __name__ == "__main__":
    unittest.main()
