import cadquery as cq
# drum section ring: R26 / R24.8, 10 long, with 3 marked plug test pieces
ring = cq.Workplane("XY").circle(26).circle(24.8).extrude(10)
parts={"drum_ring_test":ring}
for i,c in enumerate([0.10,0.15,0.20]):
    ro=24.8-c
    disc=cq.Workplane("XY").circle(ro+1.4).extrude(2)            # flange 2 thick (so it can't fall in)
    plug=cq.Workplane("XY").workplane(offset=2).circle(ro).circle(ro-1.6).extrude(4)
    p=disc.union(plug)
    # marker dots on flange face (bottom): 1/2/3
    for d in range(i+1):
        p=p.cut(cq.Workplane("XY").center(ro-2+0, -3*i/2+3*d).circle(0.8).extrude(0.6))
    # lighten flange center
    p=p.cut(cq.Workplane("XY").circle(ro-6).extrude(2))
    parts[f"plug_test_{int(c*100):02d}"]=p
for n,o in parts.items():
    cq.exporters.export(o,f"{n}.stl",tolerance=0.01,angularTolerance=0.05)
    print(n,o.val().isValid(), round(o.val().Volume()))
