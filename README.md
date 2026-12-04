CAUTION: Do not use a printed bushing where a failure can drop a door, gate, or lid onto a person. This is a demonstration and is not load rated.

# hinge-bushing-generator

[![ci](https://github.com/andrew-myers-collab/hinge-bushing-generator/actions/workflows/ci.yml/badge.svg)](https://github.com/andrew-myers-collab/hinge-bushing-generator/actions/workflows/ci.yml)

## Problem

A worn or sagging hinge often needs a small bushing. A printed bushing comes out too tight or too loose, because each plastic shrinks by a different amount and each printer prints holes undersize. This project makes a flanged hinge bushing, with an optional tilted bore, from a few caliper measurements. It applies a per-material shrink and hole compensation, and it makes a fit test coupon so you can measure the real fit before you print the bushing. OpenSCAD makes the shapes; `hbg.py` (standard library only) does the checks and the math.

## Quick start

```
python tools/gen_samples.py          # optional: rewrite the synthetic samples
python hbg.py presets
python hbg.py compute presets/HB-PLA-6.json
python hbg.py fit samples/coupon_results_ok.csv
python -m unittest discover -s tests -t .
```

Make and grade a coupon for a 6 mm pin and a 10 mm knuckle hole:

```
python hbg.py coupon --material PLA --pin 6.0 --knuckle 10.0 --out coupon.json
openscad -p coupon.json -P coupon -o coupon.stl coupon.scad
```

`python hbg.py render` writes `out/<preset>.stl`, `out/<preset>_iso.png` and `out/coupon_<preset>.stl` for the five presets. It needs OpenSCAD 2021.01 or newer. Without OpenSCAD it prints an install hint and exits 0.

## Sample output

```
Hinge bushing generator. Demonstration only. Not load rated.
Wrote presets/bushing_presets.json (5 synthetic presets, all valid)
HB-PLA-6  bore 6.250 -> 6.427  OD 10.100 -> 10.070  L 20.000 -> 20.020  tilt 2.0  min wall 1.574
Coupon results: pin clearance 0.15 mm (pin_fit 0.15), knuckle interference 0.10 mm (knuckle_fit 0.10)
```

## Sample renders from CI

The `render` job in `.github/workflows/ci.yml` builds the models with OpenSCAD and uploads `out/` as an artifact.
In the first run on GitHub Actions (2026-12-04) the job passed: 10 STL files and 5 PNG files for the presets
HB-ABS-5, HB-ASA-10, HB-PA12-6, HB-PETG-8, and HB-PLA-6. No part was printed or fit tested.

## Parameters

All lengths are in mm. Axes: the bushing axis is Z and the flange sits at z = 0.

| Key | Range | Meaning |
|---|---|---|
| `pin_diameter` | 2..25 | measured pin |
| `knuckle_bore` | 4..40 | measured hole in the hinge knuckle |
| `length` | 4..60 | bushing length |
| `flange_diameter` | 0, or knuckle_bore + 2..+ 20 | 0 means no flange |
| `flange_thickness` | 0.8..4 | flange thickness |
| `tilt_deg` | 0..8 | bore tilt about X through mid-length |
| `pin_fit` | `slip` 0.10, `running` 0.25, `loose` 0.40, or a number (-0.2..1) | pin clearance |
| `knuckle_fit` | `press` 0.10, `snug` 0.00, or a number (-0.5..1) | interference in the knuckle |
| `material` | key in `materials.json` | shrink and offset profile |
| `fn` | 24..128 | polygon sides |
| `line_width` | 0.3..0.8 | your slicer line width |

The fit names are demo allowances. They are not ISO 286 fits, and the tool does not use ISO 286 tolerance tables.

## How to measure

Measure the pin with a caliper at three places along its length and use the largest value. Measure the knuckle hole at the worn end and at the unworn end, and use the smaller value. Measure to 0.01 mm. Both numbers are the measured values, not the nominal sizes.

## Compensation formulas

Target bore `d_t = pin + pin clearance`. Target outer `D_t = knuckle + knuckle interference`. Shrink factors are `kxy = 1 + shrink_xy_pct / 100` and `kz = 1 + shrink_z_pct / 100`. Model dimensions, in this fixed order:

- bore `d_m = (d_t + hole_offset) * kxy / cos(180 / fn)`
- outer `D_m = (D_t - outer_offset) * kxy`
- flange `F_m = flange_diameter * kxy`; length `L_m = length * kz`; flange thickness `* kz`

Why the order matters: the offset is a size in the printed part, so it goes in before the shrink scales the whole part. The polygon factor is a geometry correction of the model itself, so it goes last and does not scale the offset twice. The bore uses the polygon factor because a printed polygon hole has its vertices on the circle and its flats inside the circle. The outer diameter does not use it: the vertices of the outer polygon touch the knuckle hole and the flats stay inside, so the press fit is set by the coupon result.

## Tilted bore and min wall

The bore axis turns `tilt_deg` about X through z = L/2. End offset `e = (L/2) * tan(tilt)`. Min wall at target dimensions: `w_min = D_t/2 - e - (d_t/2) / cos(tilt)`. At the top end the bore leans toward -Y. A small notch on the flange edge at +Y marks the tilt direction. A bushing with a tilt and no flange has no notch, so mark the +Y side with a pen before you remove it from the printer (HBG014).

## Coupon workflow

1. Run `hbg.py coupon` and print `coupon.scad` with `coupon.json`. The plate has 15 blind holes (labels H0..H14, 6 mm deep) and 7 pegs (labels P0..P6, 6 mm high). The default hole steps are -0.20 to +0.50 in 0.05 mm steps. The default peg steps are -0.10 to +0.20 in 0.05 mm steps.
2. Push the real pin into each hole. Grade each hole `no_fit`, `tight`, `slip`, or `loose`.
3. Press each peg into the real knuckle. Grade each peg `slip`, `tight`, or `no_fit` (`loose` is also accepted).
4. Write `kind,step_mm,result` rows, for example `hole,0.15,tight`. See `samples/coupon_results_ok.csv`.
5. Run `python hbg.py fit results.csv`. Copy the two numbers into `pin_fit` and `knuckle_fit` of your bushing file.

The pin clearance is the smallest hole step graded `slip`. The knuckle interference is the largest peg step graded `tight`.

## Check table

| ID | Severity | Meaning |
|---|---|---|
| HBG001 | error | unknown key |
| HBG002 | error | missing key |
| HBG003 | error | value is not a number |
| HBG004 | error | value out of range |
| HBG005 | error | unknown name or material |
| HBG010 | error | min wall under two line widths |
| HBG011 | error | no wall left between bore and outer (HBG010 is not also reported) |
| HBG012 | warning | flange lip under two lines wide |
| HBG013 | warning | length / pin_diameter over 6; the print may warp |
| HBG014 | warning | tilt without a flange |
| FIT001 | warning | results not monotonic |
| FIT002 | error | no hole graded `slip`, or no peg graded `tight` |
| FIT003 | error | step not in the coupon step list, or duplicate step |

Exit codes: 0 OK or warnings only; 1 any error finding or failed render check; 2 usage error, unknown preset, or unknown material.

## Limits

- The material values in `materials.json` are demo defaults, not measured data. Replace them with your own coupon results.
- No load, wear, or friction calculation. No strength claim. FDM printers only. Round pins only.
- The render and STL checks need OpenSCAD 2021.01. The unit tests do not.
- The coupon has one peg per peg step, laid out in one row.

All data is synthetic.

## References

- OpenSCAD 2021.01 User Manual.
- ISO 286-1:2010 (hole-basis, clearance and interference terms only) and ISO 286-2:2010 (named only; its tolerance tables are not used).
- ISO 4379:2024, source of the flanged bush shape names; no dimensions taken.
- ISO 294-4:2018, the definition of shrinkage percentage only; the FDM values here are not from it.
- nophead, "Polyholes" (HydraRaptor blog, 2011): the 1 / cos(180 / n) hole correction.

## License

MIT. See `LICENSE`.
