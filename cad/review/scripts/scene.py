"""Whole gripper scene in Fusion world coords (opening 30 mm as exported)."""
import numpy as np, trimesh, manifold3d as mf

AX = (0.868, -56.324)           # pinion / horn axis
DRUM_Z = -38.0


def tomf(m):
    return mf.Manifold(mf.Mesh(vert_properties=np.asarray(m.vertices, np.float32), tri_verts=np.asarray(m.faces, np.uint32)))


def ld(p):
    m = trimesh.load(p); m.merge_vertices(); M = tomf(m)
    assert M.status() == mf.Error.NoError, p
    return M


def box(x0, x1, y0, y1, z0, z1):
    return mf.Manifold.cube([x1 - x0, y1 - y0, z1 - z0]).translate([x0, y0, z0])


def cyl(x, y, d, z0, z1, seg=64):
    return mf.Manifold.cylinder(z1 - z0, d / 2, d / 2, seg).translate([x, y, z0])


def totm(M):
    me = M.to_mesh(); return trimesh.Trimesh(np.asarray(me.vert_properties)[:, :3], np.asarray(me.tri_verts))


FIX = {
    "chassis": ld("in/01_Chassis.stl"),
    "drumTop": ld("in/07_Drum_Top.stl"),
    "botF": ld("in/07_Drum_Bottom_F.stl"),
    "botR": ld("in/07_Drum_Bottom_R.stl"),
    "endP": ld("in/08_Endcap.stl"),
    "base": ld("06_Base_v4.stl"),
    "09b": ld("in/09b_Tool_Adapter_v2_plus10.stl").translate([0, 0, 10]),
    "09a": ld("in/09a_Arm_Flange.stl").translate([0, 0, 10]),
    "rail": box(AX[0] - 50, AX[0] + 50, -40.82, -33.82, -68.7, -63.9),
    "servo": box(AX[0] - 10.11, AX[0] + 35.11, AX[1] - 12.36, AX[1] + 12.36, -61.5, -32.5),
    "horn": cyl(*AX, 19.2, -65.05, -61.5),
    "pinion": ld("/home/claude/gears/out/pinion_24T_m1_v2_hub.stl").translate([AX[0], AX[1], 0]),
}
FIX["endM"] = FIX["endP"].mirror([1, 0, 0]).translate([2 * AX[0], 0, 0])

_blk = trimesh.load("in/blk.stl")
def block_at(cx):
    b = _blk.copy(); T = np.eye(4); T[:3, :3] = [[0, 0, 1], [-1, 0, 0], [0, -1, 0]]; T[:3, 3] = [cx, -37.32, -68.65]
    b.apply_transform(T); return tomf(b)

MOV_A = {"brA": ld("in/04_Bracket_A_v4.stl"), "fA": ld("in/05_Finger_A.stl"), "blkA": block_at(-13.88)}
MOV_B = {"brB": ld("in/04_Bracket_B_v4.stl"), "fB": ld("in/05_Finger_B.stl"), "blkB": block_at(15.62)}


def at_opening(g):
    s = (g - 30) / 2
    parts = dict(FIX)
    parts.update({k: v.translate([-s, 0, 0]) for k, v in MOV_A.items()})
    parts.update({k: v.translate([s, 0, 0]) for k, v in MOV_B.items()})
    return parts
