import math
import cadquery as cq

M = 1.0          # module
Z = 24           # pinion teeth
ALPHA = math.radians(20)
FACE = 6.0       # face width (pinion & rack)

# ---------- pinion ----------
rp = M * Z / 2
rb = rp * math.cos(ALPHA)
ra = rp + M
rf = rp - 1.25 * M
inv = lambda a: math.tan(a) - a
half_pitch = (math.pi / 2) / Z          # half tooth angle at pitch circle


def tooth_halfangle(r):
    a = math.acos(min(1.0, rb / r))
    return half_pitch + inv(ALPHA) - inv(a)


def pinion_profile(n_inv=14):
    pts = []
    step = 2 * math.pi / Z
    radii = [rb + (ra - rb) * i / (n_inv - 1) for i in range(n_inv)]
    for k in range(Z):
        c = k * step
        # root arc start (left of tooth) -> rising flank -> tip -> falling flank
        hb = tooth_halfangle(rb)
        flank_l = [(r, c - tooth_halfangle(r)) for r in radii]
        flank_r = [(r, c + tooth_halfangle(r)) for r in reversed(radii)]
        seg = [(rf, c - hb)] + flank_l + flank_r + [(rf, c + hb)]
        # root arc to next tooth
        nxt = c + step - hb
        for j in range(1, 4):
            seg.append((rf, c + hb + (nxt - (c + hb)) * j / 4))
        pts += seg
    return [(r * math.cos(t), r * math.sin(t)) for r, t in pts]


PCD = 14.0
pinion = (cq.Workplane("XY").polyline(pinion_profile()).close().extrude(FACE))
# center bore (also tool access) and horn-screw-head recess on the horn side (top, z=FACE)
pinion = pinion.faces("<Z").workplane().hole(3.4)
pinion = (pinion.faces(">Z").workplane().circle(3.5).cutBlind(-1.0))
# 4x M3 clearance on PCD14, button-head counterbore from the bottom (z=0)
pts4 = [(PCD / 2 * math.cos(a), PCD / 2 * math.sin(a)) for a in (0, math.pi / 2, math.pi, 3 * math.pi / 2)]
pinion = pinion.faces("<Z").workplane(centerOption="CenterOfBoundBox").pushPoints(pts4).cboreHole(3.3, 6.2, 1.8)

# ---------- rack ----------
P = math.pi * M
RACK_L = 40.0
BACK = 4.0                      # pitch line -> back face
n_teeth = 12
t_add, t_ded = M, 1.25 * M
tan = math.tan(ALPHA)
x0 = -(n_teeth - 1) * P / 2
prof = [(-RACK_L / 2, -BACK), (RACK_L / 2, -BACK), (RACK_L / 2, -t_ded)]
xs = []
for i in range(n_teeth):
    xc = x0 + i * P
    hw_root = P / 4 + t_ded * tan
    hw_tip = P / 4 - t_add * tan
    xs.append((xc - hw_root, -t_ded))
    xs.append((xc - hw_tip, t_add))
    xs.append((xc + hw_tip, t_add))
    xs.append((xc + hw_root, -t_ded))
prof += list(reversed(xs)) + [(-RACK_L / 2, -t_ded)]
rack = cq.Workplane("XY").polyline(prof).close().extrude(FACE)   # pitch line on y=0, teeth +y

# ---------- mesh test jig ----------
PL, PT = 110.0, 3.0
FENCE_Y = -BACK                 # rack back face rests on fence
offsets = [0.0, 0.1, 0.2]
xs_ax = [-35.0, 0.0, 35.0]
jig = cq.Workplane("XY").box(PL, 40, PT, centered=(True, False, False)).translate((0, FENCE_Y - 4, -PT))
jig = jig.union(cq.Workplane("XY").box(PL, 3, 5, centered=(True, False, False)).translate((0, FENCE_Y - 3, 0)))
for x, c in zip(xs_ax, offsets):
    cy = rp + c
    jig = jig.cut(cq.Workplane("XY").circle(1.4).extrude(PT + 1).translate((x, cy, -PT - 0.5)))
    # marker dots: 1/2/3 dots = +0.0/+0.1/+0.2
    n = offsets.index(c) + 1
    for d in range(n):
        jig = jig.cut(cq.Workplane("XY").circle(0.8).extrude(0.6).translate((x - (n - 1) * 1.5 + d * 3, cy + 16, -0.6)))

for name, obj in [("pinion_24T_m1", pinion), ("rack_m1_40", rack), ("mesh_test_jig", jig)]:
    cq.exporters.export(obj, f"out/{name}.step")
    cq.exporters.export(obj, f"out/{name}.stl", tolerance=0.01, angularTolerance=0.05)
    bb = obj.val().BoundingBox()
    print(name, round(bb.xlen, 2), round(bb.ylen, 2), round(bb.zlen, 2), "vol", round(obj.val().Volume(), 1))

# checks
print("pitch-circle tooth thickness", round(2 * tooth_halfangle(rp) * rp, 4), "expected", round(P / 2, 4))
print("root r", rf, "cbore edge r", PCD / 2 + 3.1, "wall", round(rf - (PCD / 2 + 3.1), 2))
