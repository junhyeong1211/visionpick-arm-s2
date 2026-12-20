from scene import *
B=FIX["base"]-box(-50.0,51.6,-73.0,-27.55,-66.0,-59.0)
t=totm(B); print('base v4 watertight',t.is_watertight,'g',round(t.volume*1.24e-3,1)); t.export('06_Base_v4.stl')
