"""Offline mat tests. Forward camera model, no PL access. Never writes a live calibration."""
import argparse
import itertools
import json
import math
import struct
from pathlib import Path
import cv2
import numpy as np
from coach import paper
from locate import DEFAULT, SparseGeometry
from key_layout import TARGETS
from paper_follow import find_sheet, templates, anchored, world

ROOT = Path(__file__).resolve().parent
LAYOUTS = {'overlay':(168.,120.,21.,120.), 'stock':(136.,112.,37.,101.)}
# Reference pose from the six-ring J6 setup. No per-user fingertip calibration.
BASE = dict(axes=[[.98531150249,.17069608991,.00490794819],
                  [-.15799962094,.92217404445,-.35303137471],
                  [.06478705771,-.34707042029,-.93559861079]],
            origin_mm=[44.2815006,-40.6126889,624.3506567])


def plane(kind, dx=0., dy=0., angle=0., thickness=2., z=0.):
    w,h = LAYOUTS[kind][:2]
    a = np.asarray(BASE['axes'])
    t = math.radians(angle)
    r = np.array([[math.cos(t),math.sin(t),0],[-math.sin(t),math.cos(t),0],[0,0,1]])
    axes = r@a
    mid = np.asarray(BASE['origin_mm'])+np.array([84+dx,60+dy,thickness])@a+[0,0,z]
    org = mid-np.array([w/2,h/2,0])@axes
    return dict(key_mm=w/7,depth_mm=h,origin_mm=org.tolist(),axes=axes.tolist(),sensor_flip_y=True)


def mat_page(kind):
    import pypdfium2 as pdf
    with pdf.PdfDocument(str(ROOT/'output/pdf/PianoMotion-Mat-A4.pdf')) as doc:
        page = doc[int(kind=='stock')]
        bitmap = page.render(scale=10*25.4/72,grayscale=True)
        image = bitmap.to_numpy().copy().reshape(bitmap.height,bitmap.width)
        assert abs(image.shape[1]-2100)<=1 and abs(image.shape[0]-2970)<=1
        return image


class Rig:
    def __init__(self,render=True):
        self.geo = SparseGeometry(DEFAULT)
        if not render:
            return
        self.texture = {kind:mat_page(kind) for kind in LAYOUTS}
        self.eyes = []
        y,x = np.mgrid[0:960,0:1280].astype('f')
        grid = np.dstack((x*.5-.25,y*.5-.25)).reshape(-1,1,2)
        with np.load(str(DEFAULT)) as data:
            for e in '12':
                Q,T = (np.eye(3),np.zeros(3)) if e=='1' else (data['R'],data['T'].reshape(3))
                rays = cv2.undistortPoints(grid,data['K'+e],data['D'+e]).reshape(960,1280,2)
                self.eyes.append((Q,T,rays[:,:,0].copy(),rays[:,:,1].copy()))

    def sensor(self, kind, cal, seed=1, blur=.45, contrast=.76, noise=3., hide=(),
               bare=False, stickers=None, sticker_span=1):
        # Inverse map calibrated rays onto a planar print. 2 x 2 subpixel samples
        # integrate over the pixel footprint before applying a blur and read noise.
        w,h,x0,y0 = LAYOUTS[kind]
        rng = np.random.RandomState(seed)
        images=[]
        for Q,T,u,v in self.eyes:
            a,b,_ = np.asarray(cal['axes'])
            origin = np.asarray(cal['origin_mm'])
            m = np.linalg.inv(np.column_stack((Q@a,Q@b,Q@origin+T))).astype('f')
            def row(i):
                return m[i,0]*u+m[i,1]*v+m[i,2]
            div = row(2)
            x,y = row(0)/div,row(1)/div
            pix = cv2.remap(self.texture[kind],(x+x0)*10-.5,(297-y-y0)*10-.5,cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_CONSTANT,borderValue=185)
            outside=(x < -11)|(x>w+11)|(y < -13)|(y>h+10)
            pix[outside] = 180
            if bare or stickers is not None:
                # Idealized repeated printed keys including both neighbouring octaves.
                # An unprinted halo is part of each 12 x 12 mm cut-out.
                pix.fill(236)
                pix[(y < -31)|(y>h+12)] = 15
                zone = (y>=0)&(y<=h)
                pix[zone & (abs((x+w/14)%(w/7)-w/14)<.32)] = 30
                local = x%w
                for j in (1,2,4,5,6):
                    pix[zone & (y>43)&(abs(local-w*j/7)<5)] = 10
                pix[(abs(y)<.3)|(abs(y-h)<.3)] = 20
                if stickers is not None:
                    for (tx,ty),(dx,dy) in zip(TARGETS,stickers):
                        u0,v0 = x-tx*w*sticker_span/168-float(dx),y-ty*h/120-float(dy)
                        mask = (abs(u0)<6)&(abs(v0)<6)
                        # First standalone decal on the first PDF page, in 0.1 mm units.
                        if mask.any():
                            sx = np.float32((u0[mask]+25)*10-.5)
                            sy = np.float32((217-v0[mask])*10-.5)
                            pix[mask] = cv2.remap(self.texture['overlay'],sx,sy,cv2.INTER_LINEAR).ravel()
            for j in hide:
                px,py = TARGETS[j]
                pix[(abs(x-px*w/168)<8)&(abs(y-py*h/120)<8)] = 22
            p = cv2.resize(pix,(640,480),interpolation=cv2.INTER_AREA)
            p = cv2.GaussianBlur(p,(0,0),blur)
            images.append(np.clip(p*contrast+14+rng.normal(0,noise,p.shape),0,255).astype('uint8'))
        return np.hstack(images)

    def check(self,kind,cal,image=None,**kw):
        w,h = LAYOUTS[kind][:2]
        if image is None:
            image = self.sensor(kind,cal,**kw)
        frame = cv2.cvtColor(image,cv2.COLOR_GRAY2BGR565).view('<u2').reshape(480,1280)
        raw = struct.pack('<4sIIQ',b'VGA6',5,1,15600)+frame.tobytes()
        result = dict(manual=False,auto=False,follow=False)
        try:
            # Exercise the actual RGB565 conversion and both coach.py entry paths.
            # Never persist the simulated plane as a measured calibration.
            out = paper(raw,w,h,flip_y=True)
            result['manual'] = True
            result['residual'] = round(max(out['plane']['max_residuals_mm']),3)
            err = np.linalg.norm(world(out['plane'])-world(cal),axis=1)
            result['manual_error_mm'] = round(float(err.max()),3)
        except ValueError as exc:
            result['manual_error'] = str(exc)
        try:
            paper(raw,flip_y=True)
            result['auto'] = True
        except ValueError as exc:
            result['auto_error'] = str(exc)
        try:
            # This tests the stereo refit and its anchors in isolation, not motion detection.
            pose,uv = find_sheet(frame,plane(kind),self.geo)
            refs = templates(frame,uv)
            err = np.linalg.norm(world(dict(cal,**pose))-world(cal),axis=1).max()
            result.update(rings=pose['rings'],corner_error_mm=round(float(err),3),
                          follow=bool(len(refs)>=4 and anchored(frame,refs) and err<4.))
        except ValueError as exc:
            result['follow_error'] = str(exc)
        return result


def simulated():
    rig = Rig()
    results={}
    for kind in LAYOUTS:
        cases = {}
        for i,(x,y,t) in enumerate(itertools.product((-15,0,15),(-10,0,10),(-6,0,6))):
            cases['pose.%d.%d.%d'%(x,y,t)] = rig.check(kind,plane(kind,x,y,t),seed=i+1)
        for h in (0,1,2,3,5):
            cases['height.%d'%h] = rig.check(kind,plane(kind,thickness=h))
        for b in (.3,.6,.9,1.2,1.5):
            cases['blur.%.1f'%b] = rig.check(kind,plane(kind),blur=b)
        for c in (.2,.35,.5,.8):
            cases['contrast.%.2f'%c] = rig.check(kind,plane(kind),contrast=c)
        for hide in ((0,),(3,),(0,1),(0,3),(4,5),(0,1,4)):
            cases['hide.'+''.join('ABCDEF'[i] for i in hide)] = rig.check(kind,plane(kind),hide=hide)
        for z in (-40,0,40,80,120):
            cases['depth.%d'%z] = rig.check(kind,plane(kind,z=z))
        if kind=='stock':
            cases['no_stickers'] = rig.check(kind,plane(kind),bare=True)
            rng = np.random.RandomState(7015)
            for i in range(20):
                offsets = rng.uniform(-1,1,(6,2))
                for mm in (0.,.5,1.,2.,3.):
                    tag='decal%.1f.%02d'%(mm,i)
                    cases[tag] = rig.check(kind,plane(kind),seed=60+i,stickers=offsets*mm)
        results[kind] = cases
    return results


if __name__ == '__main__':
    cv2.setNumThreads(1)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    results=simulated()
    args.output.write_text(json.dumps(results,indent=2),encoding='utf8')
    for kind,cases in results.items():
        for prefix in ('pose','height','blur','contrast','hide','depth','no_stickers',
                       'decal0.0','decal0.5','decal1.0','decal2.0','decal3.0'):
            group=[v for k,v in cases.items() if k.startswith(prefix)]
            if group:
                print(kind,prefix,len(group),[sum(c[f] for c in group) for f in ('manual','auto','follow')])
        print('nominal',cases['height.2'])
