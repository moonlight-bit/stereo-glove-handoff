"""Offline location of the six printed targets in one still stereo pair (R then L)."""
import argparse
import json
import math
from pathlib import Path
import sys

import cv2
import numpy as np
from calibrate import fit_plane
from piano import BASE
from key_layout import TARGETS

ROOT=BASE.parents[1]
DEFAULT=ROOT/'handoff/calibration/stereo_vga5.npz'
sys.path.insert(0,str(ROOT/'modules/vision/vivado/vga60/runtime'))
from vga_match import SparseGeometry

# A..D define the drawing frame. E and F never enter the plane fit.
SHEET=np.float32(TARGETS)


def peaks(gray,min_score=.62,radii=None):
    """Scale-space ring/cross correlation. Refine each peak in both axes."""
    if gray.shape!=(480,640) or gray.dtype!=np.uint8:
        raise ValueError('Expected 640 x 480 grayscale source')
    candidates=[]
    for rad in (np.arange(4.5,8.51,.5) if radii is None else radii):
        half=int(math.ceil(1.4*rad))
        u=np.arange(-half,half+1)/rad
        x,y=np.meshgrid(u,u)
        ring=np.exp(-.5*((np.hypot(x,y)-1.)/.11)**2)
        cross=.56*np.exp(-.5*(np.minimum(abs(x),abs(y))/.07)**2)
        model=np.uint8(255*(1.-np.maximum(ring,cross)))
        corr=cv2.matchTemplate(gray,model,cv2.TM_CCOEFF_NORMED)
        # Letters next to the keyboard can also produce weak ring responses.
        maxima=(corr>min_score)&(corr==cv2.dilate(corr,np.ones((5,5),np.uint8)))
        for j,i in zip(*np.nonzero(maxima)):
            if min(i,j,corr.shape[1]-1-i,corr.shape[0]-1-j)<1:continue
            c=corr[j,i]
            def offset(a,b):
                denom=float(2*c-a-b)
                return float(.5*(b-a)/denom) if denom>1e-6 else 0.
            candidates.append((float(c),i+half+offset(corr[j,i-1],corr[j,i+1]),
                               j+half+offset(corr[j-1,i],corr[j+1,i])))
    picks=[]
    for c,x,y in sorted(candidates,reverse=True):
        if all((x-a)**2+(y-b)**2>100 for _,a,b in picks):
            picks.append((c,x,y))
        if len(picks)>=18:break
    return picks


def identify(gray,min_score=.62,far=False):
    picks=peaks(gray,min_score,(3.,3.25,3.5,3.75,4.,4.25,4.5) if far else None)
    if len(picks)<6:
        raise ValueError('Expected six visible circular targets, found %d'%len(picks))
    xy=np.float32([pt[1:] for pt in picks])
    # Upright sheet, A near lower left. Reject a wrong orientation instead of silently mirroring.
    def along(i,j,xdir):
        dx,dy=xy[j]-xy[i]
        dx,dy=(dx,dy) if xdir else (-dy,dx)
        minimum=(191 if xdir else 138) if far else (245 if xdir else 165)
        return dx>minimum and abs(dy)<dx*.4
    found=[]
    for a in range(len(xy)):
        right=[i for i in range(len(xy)) if along(a,i,True)]
        top=[i for i in range(len(xy)) if along(a,i,False)]
        for b in right:
            for d in top:
                for c in range(len(xy)):
                    if not (along(d,c,True) and along(b,c,False)):continue
                    ids=[a,b,c,d]
                    H=cv2.getPerspectiveTransform(SHEET[:4],xy[ids])
                    expected=cv2.perspectiveTransform(SHEET[None,4:],H)[0]
                    distances=np.linalg.norm(expected[:,None,:]-xy[None,:,:],axis=2)
                    ids.extend(np.argmin(distances,axis=1))
                    if len(set(ids))==6 and distances.min(axis=1).max()<9:
                        found.append(ids)
    if len(found)!=1:
        raise ValueError('Unclear layout, found %d candidate sheets'%len(found))
    return xy[found[0]].astype(float).tolist()


def reconstruct(right,left,geo,width,depth,tolerance,source,sensor_flip_y=False):
    """Keep coordinates in first-eye optical millimetres, as in vga_joints."""
    views=[]
    for i,points in enumerate((right,left)):
        uv=np.asarray(points,float)
        if (uv.shape!=(6,2) or not np.isfinite(uv).all() or (uv<0).any()
                or (uv[:,0]>=640).any() or (uv[:,1]>=480).any()):
            raise ValueError('Invalid pixels')
        views.append(geo.rectify(i,([([0]+list(p)) for p in points],[],[]))[0])
    xyz=[]
    for u,v in zip(*views):
        point=geo.xyz(u,v)
        if point is None or abs(u[1]-v[1])>2.5:
            raise ValueError('Check R/L order and epipolar fit')
        xyz.append(point)
    truth=np.column_stack((SHEET[4:]*[width/168.,depth/120.],np.zeros(2)))
    doc=dict(source=source,key_mm=width/7.,depth_mm=depth,max_fit_error_mm=tolerance,
             corners_camera_mm=xyz[:4],check_camera_mm=xyz[4:],check_keyboard_mm=truth.tolist(),
             targets_px={'R':right,'L':left},sensor_flip_y=sensor_flip_y)
    doc['plane']=fit_plane(doc)
    return doc


def locate(right,left,geo,width=168.,depth=120.,tolerance=3.,source='synthetic'):
    return reconstruct(identify(right),identify(left),geo,width,depth,tolerance,source)


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('right',type=Path)
    ap.add_argument('left',type=Path)
    ap.add_argument('output',type=Path)
    ap.add_argument('--stereo',type=Path,default=DEFAULT)
    ap.add_argument('--width',type=float,default=168.,help='total printed keyboard width in mm')
    ap.add_argument('--depth',type=float,default=120.)
    ap.add_argument('--max-error',type=float,default=3.)
    ap.add_argument('--measured',action='store_true',help='only for a real, measured print and camera pair')
    args=ap.parse_args()
    def read(p):
        im=cv2.imdecode(np.frombuffer(p.read_bytes(),np.uint8),cv2.IMREAD_GRAYSCALE)
        if im is None:raise ValueError('Unreadable image '+str(p))
        return im
    doc=locate(read(args.right),read(args.left),SparseGeometry(args.stereo),
               args.width,args.depth,args.max_error,'measured' if args.measured else 'unverified')
    with args.output.open('x',encoding='utf8') as f:
        json.dump(doc,f,indent=2,allow_nan=False)
    print('Max A-D / E-F error (mm)',doc['plane']['max_residuals_mm'])
