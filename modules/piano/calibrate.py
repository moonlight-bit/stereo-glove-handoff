"""Fit a paper coordinate frame and two contact bands. All coordinates are in mm."""
import json
import argparse
from pathlib import Path
import numpy as np
from piano import NAMES, load


def fit(doc):
    # near left, near right, far right, far left. Keep independent check points out of the fit.
    w,d=float(doc['key_mm']),float(doc['depth_mm'])
    src=np.array(doc['corners_camera_mm'],float)
    if src.shape!=(4,3) or not np.isfinite(src).all() or not (w>0 and d>0):
        raise ValueError('Four valid corners and measured dimensions required')
    dst=np.array([[0,0,0],[7*w,0,0],[7*w,d,0],[0,d,0]],float)
    u,s,v=np.linalg.svd((src-src.mean(0)).T.dot(dst-dst.mean(0)))
    if s[1]<1:raise ValueError('Degenerate keyboard')
    axes=v.T.dot(u.T)
    if np.linalg.det(axes)<0:
        v[2]*=-1
        axes=v.T.dot(u.T)
    origin=src.mean(0)-axes.T.dot(dst.mean(0))
    def project(p):return (np.asarray(p)-origin).dot(axes.T)
    def residual(a,b):return float(np.max(np.linalg.norm(project(a)-b,axis=1)))
    check=np.asarray(doc['check_camera_mm'],float)
    truth=np.asarray(doc['check_keyboard_mm'],float)
    if (check.ndim!=2 or check.shape!=truth.shape or check.shape[1]!=3 or
        len(check)<2 or not np.isfinite(check).all() or not np.isfinite(truth).all()):
        raise ValueError('Provide at least two finite check points')
    err=[residual(src,dst),residual(check,truth)]
    if max(err)>doc['max_fit_error_mm'] or project([0,0,0])[2]<=0:
        raise ValueError('Check corner order, scale and independent residuals: %s'%err)
    out=dict(source=doc['source'],origin_mm=origin.tolist(),axes=axes.tolist(),
             key_mm=w,depth_mm=d,margin_mm=doc['margin_mm'],timeout_ms=doc['timeout_ms'],
             max_residuals_mm=err,fingers={})
    for k in NAMES:
        obs=doc['fingers'][k]
        f=float(obs['forward_mm'])
        def heights(phase):
            p=np.asarray(obs[phase],float)
            if p.ndim!=3 or p.shape[1:]!=(3,3) or len(p)<10 or not np.isfinite(p).all():
                raise ValueError('Expected 10 or more complete xyz triplets in '+phase)
            v=p[:,2]-p[:,1]
            n=np.linalg.norm(v,axis=1)[:,None]
            if np.any(n<8) or np.any(n>100):raise ValueError('Bad distal segment')
            return project(p[:,2]+v*(f/n))[:,2]
        touch=heights('touch')
        z=float(np.median(touch))
        a=float(np.percentile(touch,95))-z
        b=float(np.percentile(heights('hover'),5))-z
        if not np.isfinite([a,b]).all() or b-a<doc['min_gap_mm'] or a>=b:
            raise ValueError('%s contact/hover not separated (%.3f, %.3f)'%(k,a,b))
        out['fingers'][k]=dict(forward_mm=f,pad_mm=z,down_mm=a+.25*(b-a),up_mm=a+.75*(b-a),
                               touch_p95_mm=a,hover_p05_mm=b)
    return out


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('samples',type=Path)
    ap.add_argument('out',type=Path)
    args=ap.parse_args()
    result=fit(load(args.samples))
    with args.out.open('x',encoding='utf8') as out:
        json.dump(result,out,indent=2,allow_nan=False)
