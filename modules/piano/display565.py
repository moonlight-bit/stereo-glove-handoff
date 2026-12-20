"""A single instrument for J6. Pre-lit geometry, native RGB565 alpha composition."""
import ctypes as ct
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from concert import fingertip, target
from key_layout import NOTES, aim, DEPTH, PITCH
from piano import lib, I, load
from teaching_view import txt

W,H=1280,720
ROOT=Path(__file__).resolve().parent/'concert'
PTR=ct.c_void_p
lib.sprite565.argtypes=[PTR,PTR]+[I]*9+[ct.POINTER(I),PTR,PTR]
lib.sprite565.restype=I
lib.compile565.argtypes=[PTR,I,I,PTR]
lib.compile565.restype=None
lib.copy565.argtypes=[PTR,PTR,PTR,PTR,PTR,I]
lib.copy565.restype=None
lib.light565.argtypes=[PTR,PTR]+[I]*6+[PTR]
lib.light565.restype=None
GOLD, GREEN, RED=0xfce4,0x0691,0xe9c6


def pack(im):
    p=np.asarray(im,dtype=np.uint16)
    return ((p[:,:,0]>>3)<<11) | ((p[:,:,1]>>2)<<5) | (p[:,:,2]>>3)


def snapshot(p):
    """For offline inspection only. Conversion and file I/O stay outside timed rendering."""
    return Image.fromarray(np.stack([(p>>8)&248,(p>>3)&252,(p<<3)&248],axis=2).astype(np.uint8))


def label(w,h,text,n,color,bg,x,y,align=0):
    im=Image.new('RGB',(w,h),bg)
    txt(ImageDraw.Draw(im),x,y,text,n,color,True,align)
    return pack(im)


def sprites():
    for name in ('shadow','glyphs'):
        with Image.open(str(ROOT/(name+'.png'))) as sheet:
            for k,d in load(ROOT/(name+'.json')).items():
                rgba=sheet.crop(tuple(d['box']))
                alpha=np.asarray(rgba,dtype=np.uint32)[:,:,3]
                data=np.ascontiguousarray(pack(rgba).astype(np.uint32) | (((alpha+4)//8)<<16))
                data[alpha<4]=0
                runs=np.empty((rgba.height,16),np.int16)
                lib.compile565(data.ctypes.data,rgba.width,rgba.height,runs.ctypes.data)
                d.update(data=data,ptr=data.ctypes.data,w=rgba.width,h=rgba.height,
                         runs=runs,limits=runs.ctypes.data)
                yield k,d


class Screen:
    def __init__(self,score,source='SYNTHETIC INPUT'):
        self.notes=[n['note'] for n in score['notes']]
        self.live=source.startswith('LIVE')
        self.tiles=dict(sprites())
        with Image.open(str(ROOT/'grand.png')) as piano:
            self.base=pack(piano)
        with Image.open(str(ROOT/'keys.png')) as ids:
            self.ids=np.ascontiguousarray(ids,dtype=np.uint8)
            self.bounds={key:ids.point(lambda v:255 if v==i else 0).getbbox()
                         for i,key in enumerate(NOTES,1)}
        self.bg=self.base.copy()
        self.pixels=self.bg.copy()
        self.ptr=self.pixels.ctypes.data
        self.back=self.bg.ctypes.data
        self.dirty=(I*4)()
        self.rows=np.zeros(H,np.uint32)
        self.row_ptr=self.rows.ctypes.data
        self.layers={}
        self.damage=[]
        self.header=self.scene=None
        self.static_rows=None
        self.tips={}
        self.wrist_offsets={}
        # Prepare frequent states outside the render loop. A long lesson still
        # uses a bounded cache, and a wrong key can be composed on demand.
        self.cache={}
        for item in score['notes'][:3]:
            n,f=item['note'],item['finger']
            for played,correct in ((None,False),(n,True),(n,False)):
                self.background(n,f,played,correct)
        self.background(None,None,None,False)

    def stamp(self,x,y,tile):
        h,w=tile.shape
        self.bg[y:y+h,x:x+w]=tile
        self.pixels[y:y+h,x:x+w]=tile
        self.layers[x,y]=tile

    def blit(self,name,x,y,alpha=32,live=False,adjust=(0,0,0)):
        d=self.tiles[name]
        w,h=d['w'],d['h']
        ox,oy=d['offset']
        length,dx,dy=adjust
        skip=max(0,96-y-oy) if name.startswith('guide') else 0
        lib.sprite565(self.ptr if live else self.back,d['ptr']+4*w*skip,w,h-skip,x+ox,y+oy+skip,
                      alpha,-oy,length,dx,dy,self.dirty,d['limits']+32*skip,
                      self.row_ptr if live else self.static_rows)

    def badge(self,role,finger,x,y,**kw):
        name=role+str(finger)
        self.blit(name,x-self.tiles[name]['w']//2,y,**kw)

    def illuminate(self,note,color):
        box=self.bounds[note]
        lib.light565(self.back,self.ids.ctypes.data,NOTES.index(note)+1,color,*box,self.static_rows)

    def guide(self,note,finger,correct=False):
        x,y=target(note)
        # Offset the gold hand slightly toward its wrist. The ring stays at
        # the exact paper strike point, including the raised black key plane.
        self.blit('guide'+str(finger),x+15,y-26)
        self.badge('match' if correct else 'aim',finger,x,y)

    def setup(self):
        for note,f in (('C4',2),('D4',3)):
            self.illuminate(note,GOLD if f==2 else GREEN)
            self.badge('aim' if f==2 else 'contact',f,*target(note))
        self.pixels[:]=self.bg
        self.layers[0,96]=self.bg[96:]

    def headings(self,code,note,finger,pos,quality):
        state=(code,note,finger,pos,quality)
        if self.layers and self.header==state:
            return
        self.header=state
        self.bg[:96]=self.base[:96]
        if code not in ('done','stopped'):
            self.blit('goal'+note,38,47)
            self.badge('finger',finger,173,48)
            self.blit('name'+str(finger),196,47)
            i=pos+(code!='correct')
            if i<len(self.notes):
                self.blit('next',293,48)
                self.blit('small'+self.notes[i],360,48)
        else:
            self.blit(code,38,48)
        tag='demo' if not self.live else 'complete' if code=='done' else quality
        if code=='paper':
            tag='seeking'
        message='lost' if code=='untracked' and quality=='paused' else code
        if code=='stopped':
            tag,message='offline','resume'
        for k,y in ((tag,23),(message,61)):
            self.blit(k,1242-self.tiles[k]['w'],y)
        self.stamp(0,0,self.bg[:96,:440].view())
        self.stamp(960,0,self.bg[:96,960:].view())

    def background(self,note,f,played,correct):
        key=note,f,played,correct
        if key in self.cache:
            return self.cache[key]
        frame=self.base.copy()
        keys=np.zeros(H,np.uint32)
        hand=np.zeros(H,np.uint32)
        if note:
            self.back=frame.ctypes.data
            self.static_rows=keys.ctypes.data
            if note!=played:
                self.illuminate(note,GOLD)
            if played:
                self.illuminate(played,GREEN if correct else RED)
            self.static_rows=hand.ctypes.data
            self.guide(note,f,correct)
            self.back=self.bg.ctypes.data
            self.static_rows=None
            x,y=target(note)
            keys[y-34:y+34]|=np.uint32(((1<<((x+33)//40+1))-1)^((1<<((x-34)//40))-1))
        if len(self.cache)>=12:
            del self.cache[next(iter(self.cache))]
        self.cache[key]=((note,f),frame,keys,hand|keys)
        return self.cache[key]

    @staticmethod
    def changes(a,b):
        if a is b:
            return None
        if a is None:
            return b[3]
        # Changing feedback on the same goal leaves most of its gold hand intact.
        index=2 if a[0]==b[0] else 3
        return a[index]|b[index]

    def player(self,points,hit,code):
        self.tips={}
        if not points:
            self.wrist_offsets.clear()
            return
        roots=self.tiles['palm']['roots']
        pieces=[]
        for n,(u,v,z,angle,opacity,observed) in sorted(points.items()):
            x,y=fingertip(u,v,z)
            self.tips[n]=(x,y)
            name='bend'+str(max(0,min(9,round(angle/9))))
            length=self.tiles[name]['root'][1]
            rx,ry=roots[n-2]
            pieces.append((x-rx,y+length-ry,n,name,length,opacity,observed))
        # Solve one inferred wrist from both tracked fingers. Never anchor on the score.
        wx=round(.25*pieces[0][0]+.75*pieces[-1][0])
        wy=round(sum(p[1] for p in pieces)/len(pieces))
        if len(pieces)==2 and all(p[-1] for p in pieces):
            self.wrist_offsets={p[2]:(wx-p[0],wy-p[1]) for p in pieces}
        elif len(pieces)==1 and pieces[0][2] in self.wrist_offsets:
            # The surviving digit retains its wrist offset after the other
            # one fades. It must not jump to the centre of the palm.
            dx,dy=self.wrist_offsets[pieces[0][2]]
            wx,wy=wx+dx,wy+dy
        opacity=max(p[5] for p in pieces)
        self.blit('palm',wx,wy,opacity,True)
        for a,b,n,name,length,alpha,observed in pieces:
            x,y=self.tips[n]
            self.blit(name,x,y,alpha,True,(length,wx-a,max(32-length,wy-b)))
        for _,_,n,_,_,alpha,observed in pieces:
            x,y=self.tips[n]
            role='contact' if observed else 'wait'
            if observed and hit.get('finger')==n and code.startswith('wrong'):
                role='miss'
            self.badge(role,n,x,y,alpha=alpha,live=True)

    def copy_page(self,dst,last):
        if last is None:
            dst[:]=self.pixels
        else:
            layers,old,scene=last
            diff=self.changes(scene,self.scene)
            if diff is not None:
                old|=diff
            boxes=[]
            for pos,tile in self.layers.items():
                if layers.get(pos) is not tile:
                    x,y=pos
                    h,w=tile.shape
                    boxes.extend((x,y,x+w,y+h))
            coords=(I*len(boxes))(*boxes) if boxes else None
            lib.copy565(dst.ctypes.data,self.ptr,self.row_ptr,old.ctypes.data,coords,len(boxes)//4)
        return self.layers.copy(),self.rows.copy(),self.scene

    def paint(self,state,anchor=None):
        code,goal,hit,angles,visible,pos=state
        note,f=goal['note'],goal['finger']
        scene=(self.background(None,None,None,False) if code in ('done','paper','stopped') else
               self.background(note,f,hit.get('note'),code=='correct'))
        diff=self.changes(self.scene if self.layers else None,scene)
        lib.copy565(self.ptr,scene[1].ctypes.data,self.row_ptr,
                    diff.ctypes.data if diff is not None else None,None,0)
        self.scene=scene
        self.rows.fill(0)
        self.damage.clear()
        # Tuple inputs are for the offline pose benchmark. Practice always
        # passes an explicit dictionary, including {} during extended loss.
        if isinstance(anchor,dict):
            points=anchor
        else:
            if anchor is None:
                a,b=aim(hit.get('note',note))
                anchor=a/PITCH,b/DEPTH
            points={n:(anchor[0]+n-hit.get('finger',f),anchor[1],0.,angles[n-2] or 0.,32,True)
                    for n in visible}
        quality='live' if sum(p[-1] for p in points.values())==2 else 'hold' if len(points)==2 else 'paused'
        self.headings(code,note,f,pos,quality)
        self.player(points,hit,code)
        if code!='done' and points:
            x,y=target(note)
            self.blit('passed' if code=='correct' else 'target',x-34,y,live=True)
        return self.pixels
