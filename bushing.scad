// Flanged hinge bushing with an optional tilted bore. OpenSCAD 2021.01.
// Demonstration only. Not load rated.
// All values are model dimensions. hbg.py applies the shrink and hole compensation.
bore_d   = 6.427;   // bore diameter, polygon compensated
outer_d  = 10.07;   // body outer diameter
length   = 20.02;   // body length, z = 0 up to z = length
flange_d = 14.028;  // flange diameter, 0 for no flange
flange_t = 1.5;     // flange thickness, flange sits at z = 0
tilt_deg = 2;       // bore tilt about the X axis through z = length / 2
fn       = 48;      // polygon sides

module body() {
    cylinder(d = outer_d, h = length, $fn = fn);
    if (flange_d > 0)
        cylinder(d = flange_d, h = flange_t, $fn = fn);
}

// Small notch on the flange edge at +Y. It marks the side where the bore leans toward -Y at the top.
module mark() {
    if (flange_d > 0 && tilt_deg > 0)
        translate([-0.6, flange_d / 2 - 0.8, -0.01]) cube([1.2, 1.0, flange_t * 0.5]);
}

difference() {
    body();
    // The bore is longer than the body so it cuts through both ends.
    translate([0, 0, length / 2]) rotate([tilt_deg, 0, 0])
        translate([0, 0, -length]) cylinder(d = bore_d, h = 2 * length, $fn = fn);
    mark();
}
