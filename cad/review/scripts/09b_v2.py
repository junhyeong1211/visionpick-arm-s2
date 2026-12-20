"""09b_Tool_Adapter v2: neck +E mm so the 4 x M3 (09b -> 09a) can be inserted from below and tightened.
Disc (z -4..0) stays put; everything below z=-4 moves down by E; a Ø25/Ø21 tube fills the gap."""
import sys, numpy as np, trimesh, manifold3d as mf

E = float(sys.argv[1]) if len(sys.argv) > 1 else 10.0
C = (0.866, -56.324)              # axis of the adapter (horn centre)
SCREWS = [(C[0] + sx * 11.13, C[1] + sy * 11.13) for sx in (-1, 1) for sy in (-1, 1)]


def tomf(m):
    return mf.Manifold(mf.Mesh(vert_properties=np.asarray(m.vertices, np.float32), tri_verts=np.asarray(m.faces, np.uint32)))


def totm(M):
    me = M.to_mesh(); return trimesh.Trimesh(np.asarray(me.vert_properties)[:, :3], np.asarray(me.tri_verts))


def box(z0, z1):
    return mf.Manifold.cube([200, 200, z1 - z0]).translate([C[0] - 100, C[1] - 100, z0])


def cyl(x, y, d, z0, z1, seg=64):
    return mf.Manifold.cylinder(z1 - z0, d / 2, d / 2, seg).translate([x, y, z0])


m = trimesh.load("in/09b.stl"); m.merge_vertices(); M = tomf(m)
upper = M ^ box(-4.0, 1.0)
lower = (M ^ box(-30.0, -4.0)).translate([0, 0, -E])
tube = cyl(*C, 25.0, -4.0 - E - 0.01, -4.0 + 0.01, 128) - cyl(*C, 21.0, -5.0 - E, -3.0, 128)
N = upper + lower + tube
t = totm(N); print(f"E={E}: watertight {t.is_watertight}, height {t.bounds[1][2]-t.bounds[0][2]:.1f} mm, {t.volume*1.24e-3:.1f} g")
t.export(f"09b_Tool_Adapter_v2_plus{int(E)}.stl")

# ---------- access check (part + drum) ----------
drum_c_z = -38.0 - E                      # drum axis height in this frame (drum R26 along X)
def drum_top(y):                          # drum outer surface height under a point
    d = abs(y - C[1]); return drum_c_z + np.sqrt(max(26.0**2 - d * d, 0))

print("screw | start: head clear? | key(2.5 L, short leg 15) fits under seated head?")
for (x, y) in SCREWS:
    ds = drum_top(y)
    body = cyl(x, y, 3.2, -4.0 - 8.0, -4.0)                 # M3x8 body just entering the disc
    head = cyl(x, y, 5.8, -4.0 - 8.0 - 3.0, -4.0 - 8.0)     # socket head (d5.5, h3) at start
    key = cyl(x, y, 2.7, -7.0 - 15.0, -7.0)                 # key under a seated head (head bottom at z -7)
    vb, vh, vk = (N ^ body).volume(), (N ^ head).volume(), (N ^ key).volume()
    start_ok = vh < 1e-3 and (-4 - 11) > ds
    key_ok = vk < 1e-3 and (-7 - 15) > ds
    print(f"({x-C[0]:+.1f},{y-C[1]:+.1f}) drum top {ds:.1f} | head hits part {vh:.2f} mm3, start {'OK' if start_ok else 'NO'} "
          f"| key hits part {vk:.2f}, bottom {-22:.0f} vs drum {ds:.1f} -> {'OK' if key_ok else 'NO'}")
