import math
import cadquery as cq

M, Z, ALPHA, FACE = 1.0, 24, math.radians(20), 6.0
rp = M * Z / 2; rb = rp * math.cos(ALPHA); ra = rp + M; rf = rp - 1.25 * M
inv = lambda a: math.tan(a) - a
half_pitch = (math.pi / 2) / Z
CLR = 0.1            # backlash allowance: rack pitch line pushed out (update after jig test)

# Z levels (Fusion, origin = flange face, horn axis at X=Y=0)
Z_GEAR_TOP, Z_GEAR_BOT = -72.5, -78.5
Z_HORN = -65.05
Z_PLATE_TOP = -79.0


def th(r):
    return half_pitch + inv(ALPHA) - inv(math.acos(min(1.0, rb / r)))


def pinion_profile(n=14):
    pts, step = [], 2 * math.pi / Z
    radii = [rb + (ra - rb) * i / (n - 1) for i in range(n)]
    for k in range(Z):
        c = k * step; hb = th(rb)
        seg = [(rf, c - hb)] + [(r, c - th(r)) for r in radii] + [(r, c + th(r)) for r in reversed(radii)] + [(rf, c + hb)]
        nxt = c + step - hb
        seg += [(rf, c + hb + (nxt - c - hb) * j / 4) for j in range(1, 4)]
        pts += seg
    return [(r * math.cos(t), r * math.sin(t)) for r, t in pts]


# ---------- pinion v2: gear + hub, horn side up ----------
HUB_D, HUB_H = 20.0, Z_HORN - Z_GEAR_TOP          # 7.45
gear = cq.Workplane("XY").workplane(offset=Z_GEAR_BOT).polyline(pinion_profile()).close().extrude(FACE)
hub = cq.Workplane("XY").workplane(offset=Z_GEAR_TOP).circle(HUB_D / 2).extrude(HUB_H)
pin = gear.union(hub)
pin = pin.cut(cq.Workplane("XY").workplane(offset=Z_GEAR_BOT - 1).circle(1.7).extrude(30))          # Ø3.4 centre
pin = pin.cut(cq.Workplane("XY").workplane(offset=Z_HORN - 1.0).circle(3.5).extrude(2))            # horn screw head recess Ø7×1
pts4 = [(7 * math.cos(a), 7 * math.sin(a)) for a in (0, math.pi / 2, math.pi, 1.5 * math.pi)]
pin = pin.cut(cq.Workplane("XY").workplane(offset=Z_GEAR_BOT - 1).pushPoints(pts4).circle(1.65).extrude(30))  # M3 clearance
pin = pin.cut(cq.Workplane("XY").workplane(offset=Z_GEAR_BOT - 1).pushPoints(pts4).circle(3.1).extrude(1 + 1.8))  # button-head cbore

# ---------- rack v2 (for the bracket on -X side, rack on rail side +Y) ----------
P = math.pi * M
X0, X1 = -12.5, 27.5                       # rack ends at grip 30
YP = rp + CLR                              # pitch line
Y_BACK = YP + 4.0
n = 13
# tooth spaces centred on X = 0 + kP (mirror-symmetric with the other rack -> both mesh)
prof = [(X0, Y_BACK), (X1, Y_BACK), (X1, YP + 1.25)]
xs = []
k0 = math.ceil((X0 + P / 2) / P); k1 = math.floor((X1 - P / 2) / P)
for k in range(k1, k0 - 1, -1):           # teeth centred at (k+0.5)P, walking from +X to -X
    xc = (k + 0.5) * P
    hw_root = P / 4 + 1.25 * M * math.tan(ALPHA); hw_tip = P / 4 - M * math.tan(ALPHA)
    if xc + hw_root > X1 or xc - hw_root < X0:
        continue
    xs += [(xc + hw_root, YP + 1.25), (xc + hw_tip, YP - 1.0), (xc - hw_tip, YP - 1.0), (xc - hw_root, YP + 1.25)]
prof += xs + [(X0, YP + 1.25)]
rack = cq.Workplane("XY").workplane(offset=Z_GEAR_BOT).polyline(prof).close().extrude(FACE)
# riser joining rack to bracket plate area C (X -12.5..-3.25, Y 11..16), Z -79..-78.5
riser = cq.Workplane("XY").workplane(offset=Z_PLATE_TOP).center((-12.5 - 3.25) / 2, 13.5).rect(9.25, 5).extrude(0.5)
rack = rack.union(riser)

for name, obj in [("pinion_24T_m1_v2_hub", pin), ("rack_A_v2_joinable", rack)]:
    cq.exporters.export(obj, f"out/{name}.step")
    cq.exporters.export(obj, f"out/{name}.stl", tolerance=0.01, angularTolerance=0.05)
    bb = obj.val().BoundingBox()
    print(name, [round(v, 2) for v in (bb.xmin, bb.xmax, bb.ymin, bb.ymax, bb.zmin, bb.zmax)], "vol", round(obj.val().Volume(), 1))
print("teeth on rack:", len(xs) // 4, "hub wall at screw:", round(HUB_D / 2 - 7 - 1.65, 2))
