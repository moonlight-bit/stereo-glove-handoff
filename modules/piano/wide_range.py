"""Estimate simultaneous white-key coverage using the actual two camera calibrations.
Lengths are in mm. The fitted paper and its six markers are an independent ruler.
"""
import argparse
import json
from pathlib import Path
import cv2
import numpy as np
from key_layout import WHITE
from locate import DEFAULT

PITCH = 136./7
SEAMS = (1,2,4,5,6)


def key_count(n):
    # C..B in each full octave, no black keys beyond either end.
    return n+sum(i%7 in SEAMS for i in range(1,n))


def notes(n,octave=3):
    names = []
    for i in range(n):
        label = WHITE[i%7][0]
        suffix = str(octave+i//7)
        names.append(label+suffix)
        if i+1<n and (i+1)%7 in SEAMS:
            names.append(label+'#'+suffix)
    return names


def center(plane):
    return (np.array(plane['origin_mm'])+
            np.array([3.5*plane['key_mm'],.5*plane['depth_mm'],0])@plane['axes'])


def layout(plane,z=None):
    p = center(plane)
    return (p if z is None else p*(z/p[2])),np.asarray(plane['axes'])


def stereo():
    with np.load(str(DEFAULT)) as d:
        return dict(d)


def project(points,d):
    for eye in '12':
        p = points if eye=='1' else points@d['R'].T+d['T'].reshape(1,3)
        yield cv2.projectPoints(p,np.zeros(3),np.zeros(3),d['K'+eye],d['D'+eye])[0][:,0]


def extent(d,pose,ys,hs=(0,),clip=True,pad_px=12):
    """Continuous interval on keyboard X containing x=0 visible at all y and h samples."""
    c,axes = pose
    x = np.arange(-520.,520.01,.5)
    keep = np.ones(len(x),bool)
    for y in ys:
        for h in hs:
            pts = c + axes[0]*x[:,None]+axes[1]*y+axes[2]*h
            if clip:
                # Exactly the depth interval accepted by SparseGeometry.xyz().
                keep &= (pts[:,2]>140)&(pts[:,2]<850)
            for uv in project(pts,d):
                keep &= np.all((uv>=pad_px)&(uv<[640-pad_px,480-pad_px]),axis=1)
    intervals = np.flatnonzero(np.diff(np.r_[False,keep,False].astype(np.int8))).reshape(-1,2)
    for a,b in intervals:
        if x[a]<=0<=x[b-1]:
            return float(x[a]),float(x[b-1])
    return 0.,0.


def row(d,pose,depth=112.):
    c,a = pose
    z = c[2]
    face = (-depth/2,0,depth/2)
    raw = extent(d,pose,face,clip=False)
    flat = extent(d,pose,face)
    high = extent(d,pose,(-100,-28,25),(0,30,60))
    work = max(flat[0],high[0]),min(flat[1],high[1])
    span = max(0.,work[1]-work[0])
    # Round only the display values. Intervals assume an adjustable keyboard centre.
    return dict(z_mm=round(float(z),2),line_mm=round(float(np.linalg.norm(c)),2),
                height_mm=round(float(-c@a[2]),2),optical_mm=raw[1]-raw[0],
                plane_mm=flat[1]-flat[0],work_mm=span,work_bounds=work,
                shift_mm=sum(work)/2 if span else None,
                max_white=int(span/PITCH),fixed_white=int(2*max(0.,min(-work[0],work[1]))/PITCH),
                marker_px=round(8.*float(d['K1'][0,0])/z,2),
                ring_radius_px=round(2.2*float(d['K1'][0,0])/z,2),
                rectified_mm_per_px=round(float((d['R1']@c)[2]**2/d['P2'][0,3]),2))


def sweep(plane):
    d = stereo()
    original = row(d,layout(plane))
    outputs = []
    for z in (600,650,700,725,750,760,775,790,800,815,850,950,1050,1200,1500,1600,1700):
        outputs.append(row(d,layout(plane,z)))
    return dict(measured_pose=original,scaled_pose=outputs)


def fit_table(plane,whites=(14,15,16,18,22,29,38),pitch=PITCH):
    """Optical lower bound only. Do not remove the live tracker's 850 mm limit."""
    d = stereo()
    table = []
    for n in whites:
        low,high = 500,2050
        while high-low>1:
            z = (low+high)//2
            span = extent(d,layout(plane,z),(-56,0,56),clip=False)
            if span[1]-span[0] >= n*pitch:
                high = z
            else:
                low = z
        pose = layout(plane,high)
        r = row(d,pose)
        if r['optical_mm']<n*pitch:
            raise ValueError('Requested span not covered in the search range')
        table.append(dict(whites=n,notes=key_count(n),width_mm=round(n*pitch,2),
                          min_flat_z_mm=high,marker_px=r['marker_px'],
                          rectified_mm_per_px=r['rectified_mm_per_px']))
    return table


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sheet',type=Path)
    parser.add_argument('--out',type=Path)
    parser.add_argument('--fit',action='store_true',help='Estimate the depth for larger flat keyboards')
    args = parser.parse_args()
    plane = json.loads(args.sheet.read_text(encoding='utf8'))['plane']
    r = sweep(plane)
    print('Z    optical    plane    work    centre-shift    white   fixed   dot-px   mm/px')
    for s in [r['measured_pose']]+r['scaled_pose']:
        print('%6.1f %7.1f %7.1f %7.1f %9s %9d %6d %8.2f %8.2f'%(
            s['z_mm'],s['optical_mm'],s['plane_mm'],s['work_mm'],s['shift_mm'],
            s['max_white'],s['fixed_white'],s['marker_px'],s['rectified_mm_per_px']))
    if args.fit:
        r['optical_limits'] = fit_table(plane)
        print('Notes  width  minimum-flat-Z  dot-px  mm/px  (optics only)')
        for s in r['optical_limits']:
            print('%5d %7.1f %10d %11.2f %6.2f'%(
                s['notes'],s['width_mm'],s['min_flat_z_mm'],s['marker_px'],s['rectified_mm_per_px']))
    if args.out:
        with args.out.open('x',encoding='utf8') as out:
            json.dump(r,out,indent=2,allow_nan=False)
