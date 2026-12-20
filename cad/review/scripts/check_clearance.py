from scene import *
import numpy as np, trimesh
def gap(A,B,n=6000):
    return A.min_gap(B, 10.0)
    a,b=totm(A),totm(B)
    if a.area>b.area: a,b=b,a
    pts,_=trimesh.sample.sample_surface(a,n,seed=1)
    pts=np.vstack([pts,a.vertices])
    _,d,_=trimesh.proximity.closest_point(b,pts)
    return d.min()
pairs=[("drumTop","chassis"),("drumTop","servo"),("botF","chassis"),("botF","rail"),("botF","blkA"),("botF","blkB"),("botR","chassis"),
       ("base","brA"),("base","brB"),("base","fA"),("base","fB"),("base","chassis"),("base","rail"),("base","blkA"),("base","blkB"),
       ("pinion","base"),("fA","fB"),("brA","brB"),("chassis","brA"),("chassis","brB"),("chassis","blkA"),("endP","base"),("09b","servo")]
for g in (30,65):
    P=at_opening(g); out=[]
    for a,b in pairs:
        out.append(f"{a}-{b}:{gap(P[a],P[b]):.2f}")
    print(g, ' '.join(out))
