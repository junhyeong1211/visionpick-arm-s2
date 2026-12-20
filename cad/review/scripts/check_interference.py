import itertools, sys
from scene import *
SKIP = {frozenset(p) for p in [("brA","blkA"),("brB","blkB"),("brA","fA"),("brB","fB"),("blkA","rail"),("blkB","rail"),
        ("pinion","brA"),("pinion","brB"),("09b","09a"),("09b","chassis"),("09b","drumTop"),("horn","pinion"),("servo","chassis"),
        ("horn","servo"),("rail","chassis"),("botF","base"),("botR","base"),("drumTop","botF"),("drumTop","botR"),
        ("endP","drumTop"),("endP","botF"),("endP","botR"),("endM","drumTop"),("endM","botF"),("endM","botR"),("base","chassis")]}
res = {}
for g in [30, 35, 45, 55, 65]:
    P = at_opening(g)
    for a, b in itertools.combinations(P, 2):
        if frozenset((a, b)) in SKIP: continue
        v = (P[a] ^ P[b]).volume()
        if v > 0.05: res.setdefault((a, b), {})[g] = round(v, 2)
for k, v in sorted(res.items()): print(k, v)
print("done")
