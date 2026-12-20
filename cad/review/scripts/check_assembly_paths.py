from scene import *
import numpy as np
def run(moving, static, path, label):
    for d in path:
        for a,A in moving.items():
            A2=A.translate(d)
            for b,B in static.items():
                v=(A2^B).volume()
                if v>0.05: print(label,'-> BLOCKED at',np.round(d,1),a,'x',b,round(v,2)); return False
    print(label,'-> OK'); return True
for g in (30,45):
    P=at_opening(g); base_static=["chassis","rail","servo","horn","pinion","brA","brB","fA","fB","blkA","blkB"]
    S=lambda names:{k:P[k] for k in names}
    print(f'== opening {g}')
    run({"botF":P["botF"]}, S(base_static), [(0,0,z) for z in np.arange(40,-0.01,-0.5)], "botF down from above (before Top)")
    run({"botF":P["botF"]}, S(base_static+["drumTop","09b"]), [(x,0,0) for x in np.arange(100,-0.01,-1)], "botF slide along +X (after Top)")
    run({"botR":P["botR"]}, S(base_static+["drumTop","09b"]), [(x,0,0) for x in np.arange(100,-0.01,-1)], "botR slide along +X (after Top)")
    st=S(base_static+["drumTop","09b","botF","botR"])
    run({"endP":P["endP"]}, st, [(x,0,0) for x in np.arange(25,-0.01,-0.5)], "endcap+ along X (before base)")
    run({"endM":P["endM"]}, st, [(-x,0,0) for x in np.arange(25,-0.01,-0.5)], "endcap- along X (before base)")
    st=S(base_static+["drumTop","09b","botF","botR","endP","endM"])
    run({"base":P["base"]}, st, [(0,0,z) for z in np.arange(-70,0.01,0.5)], "base up from below (last)")
