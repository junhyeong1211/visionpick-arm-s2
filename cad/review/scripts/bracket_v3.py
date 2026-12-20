"""v3: both brackets held by 3 screws (triangle).
A: pad + 3rd M2 button screw (from v2) + A rack top trimmed 2 mm where it passes under B's block.
B: pad under its block's inner half + 3rd M2 COUNTERSUNK screw (flush, so A's rack can pass under it).
Finger holes 3.4 on both. World coords from Fusion, opening 30 mm."""
import numpy as np, trimesh, manifold3d as mf

Z_TOP, Z_PAD_BOT = -71.9, -73.9
Z_LOW_TOP, Z_LOW_BOT = -79.0, -81.0
Y_NEW, Y_BLOCK_MIN = -43.32, -45.82
RACK_A_TOP_NEW = -74.5          # was -72.5 -> face width 6 -> 4 on the trimmed part


def tomf(m):
    return mf.Manifold(mf.Mesh(vert_properties=np.asarray(m.vertices, np.float32),
                               tri_verts=np.asarray(m.faces, np.uint32)))


def totm(M):
    me = M.to_mesh()
    return trimesh.Trimesh(np.asarray(me.vert_properties)[:, :3], np.asarray(me.tri_verts))


def box(x0, x1, y0, y1, z0, z1):
    return mf.Manifold.cube([x1 - x0, y1 - y0, z1 - z0]).translate([x0, y0, z0])


def cyl(x, y, d, z0, z1, d_top=None):
    return mf.Manifold.cylinder(z1 - z0, d / 2, (d_top or d) / 2, 64).translate([x, y, z0])


def load(n):
    m = trimesh.load(f"in/{n}.stl"); m.merge_vertices(); return tomf(m)


def fingers(M, x):
    for fy in (-49.32, -63.32):
        M = M - cyl(x, fy, 3.4, Z_LOW_BOT - 0.1, Z_LOW_TOP + 0.1)
    return M


# ---------- A ----------
A = load("A")
A = A + box(-25.10, -12.60, Y_BLOCK_MIN, -39.5, Z_PAD_BOT, Z_TOP)
A = A - cyl(-17.88, Y_NEW, 2.4, Z_PAD_BOT - 0.1, Z_TOP + 0.1)            # 3rd screw (button head)
A = A - cyl(-17.88, Y_NEW, 4.0, Z_LOW_BOT - 0.1, Z_PAD_BOT - 0.15)      # tool bore
A = A - box(7.4, 29.0, -45.6, -40.0, RACK_A_TOP_NEW, -72.3)             # trim rack top under B's pad
A = fingers(A, -23.13)

# ---------- B ----------
B = load("B")
B = B + box(14.40, 26.90, Y_BLOCK_MIN, -39.5, Z_PAD_BOT, Z_TOP)
x = 19.62
B = B - cyl(x, Y_NEW, 2.4, Z_PAD_BOT - 0.1, Z_TOP + 0.1)
B = B - cyl(x, Y_NEW, 4.2, Z_PAD_BOT - 0.01, Z_PAD_BOT + 0.9, d_top=2.4)  # 90 deg countersink, head flush
B = B - cyl(x, Y_NEW, 4.2, Z_LOW_BOT - 0.1, Z_LOW_TOP + 0.1)            # tool / screw bore in lower plate
B = fingers(B, 24.87)

for n, M in (("A", A), ("B", B)):
    t = totm(M)
    print(n, "watertight", t.is_watertight, "mass PLA g", round(t.volume * 1.24e-3, 2))
    t.export(f"04_Bracket_{n}_v3.stl")
