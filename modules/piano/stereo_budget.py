"""Offline field-of-view estimate. Optical Z in camera R, measures horizontal spans."""
from pathlib import Path
import cv2
import numpy as np


def coverage(path,depths=(600,650,700,750,800,850,900),margin=12):
    with np.load(str(path),allow_pickle=False) as d:
        w,h=d['image_size']
        x=np.arange(-400.,900.,.25)
        fb=d['P2'][0,3]
        for z in depths:
            # Both cameras must see the whole 120 mm strip at this depth.
            ok=np.ones(len(x),bool)
            for y in (-60.,0.,60.):
                pts=np.column_stack((x,np.full_like(x,y),np.full_like(x,z)))
                for eye in '12':
                    xyz=pts if eye=='1' else pts@d['R'].T+d['T'].reshape(1,3)
                    uv=cv2.projectPoints(xyz,np.zeros(3),np.zeros(3),d['K'+eye],d['D'+eye])[0][:,0]
                    ok&=np.all((uv>=margin)&(uv<[w-margin,h-margin]),axis=1)
            spans=np.flatnonzero(np.diff(np.r_[False,ok,False])).reshape(-1,2)
            width=max(((b-a)*.25 for a,b in spans),default=0.)
            yield z,width,8*d['K1'][0,0]/z,z*z/fb


if __name__=='__main__':
    print('Z_mm   shared_mm   8mm_marker_px   depth_mm_per_px')
    for v in coverage(Path(__file__).resolve().parents[2]/'handoff/calibration/stereo_vga5.npz'):
        print('%4d %10.1f %15.1f %17.2f'%v)
