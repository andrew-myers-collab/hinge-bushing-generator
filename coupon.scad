// Fit test coupon: blind holes for the pin, pegs for the knuckle. OpenSCAD 2021.01.
// Demonstration only. Not load rated.
// hole_d and peg_d hold model diameters from hbg.py. Index 0 is the first step.
hole_d     = [6.2, 6.4, 6.6];
peg_d      = [9.9, 10.0, 10.1];
hole_depth = 6;
peg_h      = 6;
gap        = 3;
engrave    = 0.4;

plate_t = hole_depth + 1;                  // 1 mm floor under each blind hole
lab_h   = 5;                               // height of a label band
pitch   = max(max(hole_d), max(peg_d)) + gap;
n       = max(len(hole_d), len(peg_d));
// Bands along Y: holes, hole labels, pegs, peg labels.
y_hole  = 0;
y_hlab  = pitch;
y_peg   = pitch + lab_h;
y_plab  = 2 * pitch + lab_h;
width   = n * pitch;
depth   = 2 * pitch + 2 * lab_h;

module label(txt, x, y) {
    translate([x, y, plate_t - engrave])
        linear_extrude(height = engrave + 0.01)
            text(txt, size = 3, halign = "center", valign = "center");
}

difference() {
    cube([width, depth, plate_t]);
    for (i = [0 : len(hole_d) - 1])
        translate([(i + 0.5) * pitch, y_hole + pitch / 2, plate_t - hole_depth])
            cylinder(d = hole_d[i], h = hole_depth + 0.01, $fn = 48);
    for (i = [0 : len(hole_d) - 1])
        label(str("H", i), (i + 0.5) * pitch, y_hlab + lab_h / 2);
    for (i = [0 : len(peg_d) - 1])
        label(str("P", i), (i + 0.5) * pitch, y_plab + lab_h / 2);
}

for (i = [0 : len(peg_d) - 1])
    translate([(i + 0.5) * pitch, y_peg + pitch / 2, plate_t - 0.01])
        cylinder(d = peg_d[i], h = peg_h + 0.01, $fn = 48);
