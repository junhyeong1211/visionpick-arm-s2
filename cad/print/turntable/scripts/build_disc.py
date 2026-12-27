import numpy as np, trimesh, manifold3d as m3
from manifold3d import Manifold as M, CrossSection as C
# 좌표: u = 원판에서 멀어지는 쪽, v = 옆, z = 합판 윗면부터 높이. 원점 = 모터 축
MDF=(19.1,28.1); RD=170; F=37.; T=5.; R=20.
box=lambda a,b:M.cube([b[i]-a[i] for i in range(3)]).translate(a)
cyl=lambda r,z0,z1,u=0,v=0:M.cylinder(z1-z0,r,r,360 if r>100 else 96).translate([u,v,z0])
def slot(w,l,z0,z1,u,v):
    return M.batch_hull([cyl(w/2,z0,z1,u-l/2,v),cyl(w/2,z0,z1,u+l/2,v)])
# --- 거치대
b=box([-21.5,-29,F-T],[27,29,F])+box([-16,24,0],[27,29,F])+box([-16,-29,0],[27,-24,F])+box([25,-29,0],[58,29,F])
b-=cyl(11.9,F-T-1,F+1)
for u in(-15.5,15.5):
    for v in(-15.5,15.5): b-=cyl(1.7,F-T-1,F+1,u,v)+cyl(3.3,F-T-1,F-T+2.2,u,v)
for v in(-15,15): b-=slot(4.8,12,-1,F+1,42,v)+slot(10.5,12,13,F+1,42,v)
# --- 바퀴 (심 Ø38 + 실리콘 1mm = Ø40)
def wheel(d,flat,dots):
    w=cyl(19,0,12)-(cyl(d/2,-1,13)-box([-5,flat-d/2,-2],[5,5,14]))
    for k in range(6):
        a=np.radians(60*k+30); w-=cyl(4.2,-1,13,11.2*np.cos(a),11.2*np.sin(a))
    for k in range(dots): w-=cyl(.8,11.4,13,16.6*np.cos(.13*(k-(dots-1)/2)+np.pi/2),16.6*np.sin(.13*(k-(dots-1)/2)+np.pi/2))
    return w
W1,W2=wheel(5.15,4.65,1),wheel(5.3,4.8,2)
def tm(x):
    q=x.to_mesh();return trimesh.Trimesh(q.vert_properties[:,:3],q.tri_verts)
up=b.rotate([180,0,0]); up=up.translate([0,0,F])
two=W1+W2.translate([44,0,0])
for n,x in(("motor_mount",up),("wheel_x2",two)):
    t=tm(x);t.apply_translation(-np.r_[t.bounds.mean(0)[:2],t.bounds[0][2]]);t.export(n+".stl")
    print(n,"막힘 없음",t.is_watertight,"조각",len(t.split()),"크기",t.extents.round(1),"부피 cm3",round(t.volume/1000,1))
# --- 겹침 검사
disc=cyl(RD,*MDF,-(RD+R),0); motor=box([-21.15,-21.15,F],[21.15,21.15,F+37.5])+cyl(11.25,F-2.5,F); 
wz=17.5; wh=cyl(R,wz,wz+12)
for off in(0,-6,6):
    B=b
    d=disc.translate([-off if off<0 else 0,0,0]) if False else disc
    print("거치대-원판",(b.translate([off,0,0])^d).volume().__round__(2),"offset",off)
print("거치대-바퀴",round((b^wh).volume(),3),"거치대-모터",round((b^motor).volume(),3),"바퀴-원판(살짝 닿음=0)",round((wh^disc).volume(),3))
heads=M()
for u in(-15.5,15.5):
    for v in(-15.5,15.5): heads+=cyl(2.75,F-T-.8,F-T+2.2,u,v)
print("나사 머리-바퀴",(heads^wh).volume(),"나사 머리-원판",(heads^disc).volume())
print("축 끝 높이",F-21,"또는",F-23.5,"바퀴",wz,wz+12)
# 합판 안에 들어오는지 (모터 축: 왼쪽 536, 벽 쪽 78)
e=np.array([121,-147])/np.hypot(121,147);p=np.array([-e[1],e[0]])
for u,v in((58,29),(58,-29),(25,29),(-16,-29),(-16,29)): print("모서리",(u,v),(np.array([536,78])+u*e+v*p).round(1))
