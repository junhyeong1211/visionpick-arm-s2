"""v4: bracket lower-plate neck reinforcement + base slot/rail clearance."""
import numpy as np, trimesh, manifold3d as mf


def tomf(m):
    return mf.Manifold(mf.Mesh(vert_properties=np.asarray(m.vertices, np.float32),
                               tri_verts=np.asarray(m.faces, np.uint32)))


def totm(M):
    me = M.to_mesh()
    return trimesh.Trimesh(np.asarray(me.vert_properties)[:, :3], np.asarray(me.tri_verts))


def load(p):
    m = trimesh.load(p); m.merge_vertices(); M = tomf(m)
    assert M.status() == mf.Error.NoError, (p, M.status())
    return M


def box(x0, x1, y0, y1, z0, z1):
    return mf.Manifold.cube([x1 - x0, y1 - y0, z1 - z0]).translate([x0, y0, z0])


def cyl(x, y, d, z0, z1):
    return mf.Manifold.cylinder(z1 - z0, d / 2, d / 2, 64).translate([x, y, z0])


Z_LOW = (-81.0, -79.0)

# ---- brackets: the 3rd-screw tool bore (d4) sat on the 6.5 mm neck that joins the finger plate.
# Widen the neck with a lower-plate pad around the bore (>= 4.5 mm of material around it), re-cut the bore.
for n, pad, bore, fx in (("A3", (-24.6, -9.0), (-17.88, -43.32), -23.13), ("B3", (12.0, 26.6), (19.62, -43.32), 24.87)):
    M = load(f"in/{n}.stl")
    M = M + box(pad[0], pad[1], -48.5, -39.0, *Z_LOW)
    M = M - cyl(bore[0], bore[1], 4.0, Z_LOW[0] - 0.1, Z_LOW[1] + 0.05)
    for fy in (-49.32, -63.32):                      # keep finger holes (M3) open
        M = M - cyl(fx, fy, 3.4, Z_LOW[0] - 0.1, Z_LOW[1] + 0.1)
    t = totm(M); print(n, "watertight", t.is_watertight, "g", round(t.volume * 1.24e-3, 2))
    t.export(f"04_Bracket_{n[0]}_v4.stl")

# ---- base
B = load("in/base.stl")
# 1) rail clearance: the corner columns + fillets reached y -34.3, rail edge is y -33.8, rail bottom z -68.7
B = B - box(-53.0, 54.8, -41.8, -33.0, -69.7, -59.0)
# 2) finger slots: 25 -> 28 mm (y), 1 mm x 45 deg lead-in chamfer on the entry (bottom) face
for x0, x1 in ((-50.6, -10.6), (12.4, 52.4)):
    cx, w = (x0 + x1) / 2, x1 - x0
    cy, h = -56.3, 28.0
    B = B - box(x0, x1, cy - h / 2, cy + h / 2, -83.5, -79.5)
    cs = mf.CrossSection.square([w + 2, h + 2], True)
    ch = mf.Manifold.extrude(cs, 1.0, 0, 0.0, [w / (w + 2), h / (h + 2)]).translate([cx, cy, -83.0 - 0.0])
    B = B - ch.translate([0, 0, 0]) - box(cx - (w + 2) / 2, cx + (w + 2) / 2, cy - (h + 2) / 2, cy + (h + 2) / 2, -83.6, -83.0)
t = totm(B); print("base watertight", t.is_watertight, "g", round(t.volume * 1.24e-3, 2))
t.export("06_Base_v3.stl")
