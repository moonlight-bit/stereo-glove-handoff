"""Exercise the locator using optical projections of the printable PDF, no real hands."""
import sys
from pathlib import Path

import cv2
import numpy as np
from locate import DEFAULT, SparseGeometry, identify, reconstruct, SHEET


def simulate(path):
    gray=cv2.imdecode(np.frombuffer(Path(path).read_bytes(),np.uint8),0)
    # Render at 92 dpi or higher. Pixel centres refer to the same millimetre scale.
    scale=gray.shape[1]/210.
    g=SparseGeometry(DEFAULT)
    with np.load(str(DEFAULT),allow_pickle=False) as d:
        rot,shift=d['R'],d['T'].reshape(3)
    rng=np.random.RandomState(42)
    uv=np.indices((480,640))[::-1].transpose(1,2,0).astype(float).reshape(-1,1,2)
    rays=[]
    for i,(k,dist,_,_) in enumerate(g.views):
        r=cv2.undistortPoints(uv,k,dist).reshape(-1,2)
        rays.append(np.column_stack((r,np.ones(len(r)))) @ (rot if i else np.eye(3)))
    beam=rays[0][240*640+320]
    passed=0
    for z,tilt,roll in [(380,0,0),(400,0,0),(450,0,0),(470,4,3),(490,-6,5),(500,0,0),
                        (510,3,-4),(540,0,0),(570,-4,-3),(600,0,0)]:
        frame=cv2.Rodrigues(np.radians([tilt,0.,roll]))[0]@np.diag([1.,-1.,-1.])
        center=beam*z-[17.,0.,0.]
        corners=np.column_stack((SHEET-[84.,60.],np.zeros(6)))@frame.T+center
        marks=[]
        for i,(k,dist,_,_) in enumerate(g.views):
            marks.append(cv2.projectPoints(corners,rot if i else np.eye(3),
                     shift if i else np.zeros(3),k,dist)[0].reshape(-1,2))
        margin=np.min([np.min(marks),np.min([639.,479.]-np.asarray(marks))])
        prefix='Z=%d tilt=%+d roll=%+d min edge=%5.1f px'%(z,tilt,roll,margin)
        views=[]
        try:
            for i in range(2):
                origin=-rot.T@shift if i else np.zeros(3)
                offset=(origin-center)@frame
                directions=rays[i]@frame
                hit=offset-directions*(offset[2]/directions[:,2:3])
                xy=((hit[:,:2]*[1.,-1.]+[105.,149.])*scale-.5).reshape(480,640,2)
                image=cv2.remap(gray,np.float32(xy),None,cv2.INTER_LINEAR,borderValue=140)
                image=cv2.GaussianBlur(image,(3,3),.55)
                image=np.uint8(np.clip(18+.81*image+rng.normal(0,2.5,image.shape),0,255))
                views.append(identify(image))
            fit=reconstruct(*views,g,168.,120.,3.,'synthetic')
        except ValueError as e:
            print(prefix,'rejected',e)
            if margin>16:raise
            continue
        actual=np.array(fit['corners_camera_mm']+fit['check_camera_mm'])
        worst=float(np.max(np.linalg.norm(actual-corners,axis=1)))
        print(prefix,'3D max %.3f mm, fit/check max %.3f / %.3f'%tuple([worst]+fit['plane']['max_residuals_mm']))
        assert worst<3. and margin>0
        if z==500:
            # Wrong DDR eye order and an outlier in an independent check must fail closed.
            for a,b in [(views[1],views[0]),(views[0],np.asarray(views[1]).copy())]:
                if isinstance(b,np.ndarray):b[4,0]+=5.
                try:reconstruct(a,b,g,168.,120.,3.,'synthetic')
                except ValueError:pass
                else:raise AssertionError('Invalid correspondence accepted')
            try:identify(np.ascontiguousarray(image[::-1,::-1]))
            except ValueError:pass
            else:raise AssertionError('Inverted sheet accepted')
        passed+=1
    assert passed>=7


if __name__=='__main__':simulate(sys.argv[1])
