"""Offline only. Bake MuJoCo Menagerie's Shadow Hand E3M5 visual meshes for J6.

Load the right palm subtree directly from the pinned MJCF. No collision proxies,
dynamics engine, renderer or OBJ parser needed on the Zynq.
"""
from functools import lru_cache
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET
import cv2
import numpy as np
from scipy.spatial.transform import Rotation

SRC=Path('build/shadow_hand')
OUT=Path('concert')
S=3
MODEL=ET.parse(str(SRC/'right_hand.xml'))
PALM=MODEL.find(".//body[@name='rh_palm']")
AXES={d.get('class'):d.find('joint').get('axis','1 0 0')
      for d in MODEL.iter('default') if d.find('joint') is not None}


def vec(s):
    return np.fromstring(s,sep=' ')


@lru_cache(None)
def obj(name):
    v,t=[],[]
    for line in (SRC/'assets'/(name+'.obj')).read_text().splitlines():
        if line.startswith('v '):
            v.append(vec(line[2:]))
        elif line.startswith('f '):
            t.append([int(k.split('/')[0])-1 for k in line.split()[1:]])
    return np.array(v),np.array(t)


def transform(node,origin,rot,pose):
    quat=vec(node.get('quat','1 0 0 0'))
    offset=vec(node.get('pos','0 0 0'))*1000
    origin=origin+rot@offset
    rot=rot@Rotation.from_quat(np.roll(quat,-1)).as_matrix()
    for j in node.findall('joint'):
        axis=vec(j.get('axis',AXES[j.get('class')]))
        angle=pose.get(j.get('name')[3:],0.)
        rot=rot@Rotation.from_rotvec(axis*angle).as_matrix()
    return origin,rot


def raster(group='full',bend=0,active=2):
    teacher=group=='full'
    scale=2.34 if teacher else 2.24
    pose={'THJ5':.44,'THJ4':.25,'THJ2':.3,'THJ1':.25,'LFJ5':.14}
    for j,f in enumerate(('FF','MF','RF','LF'),2):
        # Coupled unmeasured joints are for visualisation only.
        spread=[-.165,-.025,-.18,-.26][j-2]
        if teacher:
            a,b,c=(.05,.19,.14) if j==active else (.45,1.11,.63)
        elif j<4:
            a,b,c=-.045+.14*bend,.08+.63*bend,.06+.32*bend
            spread=0.
        else:
            a,b,c=.1,.53,.27
        pose.update({f+'J4':spread,f+'J3':a,f+'J2':b,f+'J1':c})
    pts={}
    triangles=[]
    materials=[]
    basis=np.array([[-1.,0,0],[0,0,-1],[0,1,0]])
    view=Rotation.from_euler('z',-2.46 if teacher else 0.).as_matrix()@basis@Rotation.from_euler('x',.21).as_matrix()

    def walk(node,origin,rot):
        name=node.get('name')[3:]
        if group=='palm' and name[:2] in ('ff','mf'):
            return
        if group=='finger' and name!='palm' and name[:2]!='ff':
            return
        o,r=transform(node,origin,rot,pose)
        pts[name]=o
        for m in node.findall("geom[@class='plastic_visual']"):
            if group=='finger' and name=='palm':
                continue
            a,b=transform(m,o,r,pose)
            v,t=obj(m.get('mesh'))
            triangles.append((v@b.T+a)[t])
            materials.extend([1 if 'knuckle' in name else 2 if 'distal' in name else 0]*len(t))
        if name.endswith('distal'):
            pts[name[:2]+'pad']=o+r@np.array([0.,0.,20.])
        for sub in node.findall('body'):
            walk(sub,o,r)
    walk(PALM,np.zeros(3),view)
    tri=np.concatenate(triangles)
    # Ortho painter. Supersample the OBJ facets and light the visible faces.
    norm=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
    # The camera basis is reflected in screen Y.
    norm/=np.maximum(1e-10,np.linalg.norm(norm,axis=1))[:,None]
    n=np.where((norm[:,2]<0)[:,None],-norm,norm)
    x,y,z=n.T
    surf=np.array(materials)
    diffuse=np.maximum(0,-.59*x-.43*y+.65*z)
    edge=(1-z)**2
    strip=np.exp(-((x+.51)/.12)**2-(y/.52)**2)
    light=np.clip(.10+.47*diffuse+strip*.42+edge*.55+.32*np.exp(-((x-.76)/.11)**2)
                  +.19*(surf==1)-.035*(surf==2),0,1)
    anchor=pts[('ff' if active==2 else 'mf')+'pad'] if teacher else pts.get('ffpad',pts['palm'])
    shift=(tri[:,:,:2]-anchor[:2])*scale
    lo=np.floor(shift.min(axis=(0,1))).astype(int)-14
    hi=np.ceil(shift.max(axis=(0,1))).astype(int)+15
    w,h=hi-lo
    raster=np.zeros((h*S,w*S),np.uint8)
    poly=np.rint((shift-lo)*S).astype(np.int32)
    luminance=(light*246+8).astype(int).tolist()
    for i in np.argsort(tri[:,:,2].mean(axis=1)):
        cv2.fillConvexPoly(raster,poly[i],luminance[i])
    silhouette=(raster!=0).astype(np.uint8)
    rim=cv2.dilate(silhouette,np.ones((5,5),np.uint8))-cv2.erode(silhouette,np.ones((6,6),np.uint8))
    sm=cv2.GaussianBlur(raster,(5,5),1.)
    lum=sm/255.
    if teacher:
        palette=[[113,58,6],[174,91,6],[223,143,22],[254,191,61],[255,218,117],[255,249,205]]
        alpha=silhouette*(.43+.26*lum)
    else:
        palette=[[4,20,29],[11,50,62],[26,75,88],[73,127,137],[154,213,218],[237,255,255]]
        alpha=silhouette*(.86-.08*lum)
    palette=np.array(palette)
    rgb=np.stack([np.interp(lum,np.linspace(0,1,6),c) for c in palette.T],axis=-1)
    edge_color=[255,216,104] if teacher else [92,238,240]
    rgb[rim>0]=edge_color
    alpha[rim>0]=.98
    # Bake soft contact shadows and a thin, luminous outer rim.
    shadow=cv2.GaussianBlur(np.roll(silhouette,(6*S,3*S),axis=(0,1))*255,(0,0),4*S)/255.
    halo=cv2.GaussianBlur(rim*255,(0,0),2*S)/255.
    rgb=rgb*alpha[:,:,None]
    rgb+=((1-alpha)*halo)[:,:,None]*edge_color
    alpha+=(1-alpha)*(halo+.38*shadow*(1-halo))
    rgba=cv2.resize(np.dstack((rgb,alpha*255)),(w,h),interpolation=cv2.INTER_AREA)
    rgba[:,:,:3]/=np.maximum(rgba[:,:,3:],1)/255.
    rgba[rgba[:,:,3]<3]=0
    # Offsets relative to the centre of the pad (or to the palm origin).
    data={'offset':lo.tolist()}
    if group=='finger':
        data['root']=np.rint((pts['ffknuckle']-anchor)[:2]*scale).astype(int).tolist()
    if group=='palm':
        data['roots']=[np.rint(view[:2]@vec(PALM.find("body[@name='rh_"+k+"knuckle']").get('pos'))*1000*scale).astype(int).tolist()
                       for k in ('ff','mf')]
    return np.uint8(np.clip(rgba,0,255)),data


if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    shutil.copyfile(SRC/'LICENSE',OUT/'SHADOW_LICENSE.txt')
    items=[('guide2',raster()),('guide3',raster(active=3)),('palm',raster('palm'))]
    items+=[('bend%d'%i,raster('finger',i/9.)) for i in range(10)]
    table={}
    w=max(im.shape[1] for _,(im,d) in items)
    sheet=np.zeros((sum(im.shape[0] for _,(im,d) in items),w,4),np.uint8)
    top=0
    for name,(im,d) in items:
        h,w=im.shape[:2]
        sheet[top:top+h,:w]=im
        table[name]=dict(d,box=[0,top,w,top+h])
        top+=h
    cv2.imwrite(str(OUT/'shadow.png'),cv2.cvtColor(sheet,cv2.COLOR_RGBA2BGRA))
    (OUT/'shadow.json').write_bytes((json.dumps(table,indent=2)+'\n').encode('utf8'))
