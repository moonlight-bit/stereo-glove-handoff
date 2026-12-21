"""A single instrument for J6. Pre-lit geometry, native RGB565 alpha composition."""
import ctypes as ct
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from concert import fingertip, target
import posture
from repertoire import keys,steps
from key_layout import NOTES, aim, DEPTH, PITCH
from piano import lib, I, load
from teaching_view import txt

W,H=1280,720
ROOT=Path(__file__).resolve().parent/'concert'
PTR=ct.c_void_p
lib.joint565.argtypes=[PTR,PTR]+[I]*11+[PTR,PTR,I,PTR,I]
lib.joint565.restype=None
lib.tile565.argtypes=[PTR,PTR]+[I]*5+[PTR,PTR]
lib.tile565.restype=None
lib.compile565.argtypes=[PTR,I,I,PTR]
lib.compile565.restype=None
lib.palm565.argtypes=[PTR,PTR,PTR,I,I,I,I,PTR,PTR]
lib.palm565.restype=None
lib.prepare_palm565.argtypes=[PTR,I,I,PTR,PTR]
lib.prepare_palm565.restype=None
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
                if name=='shadow':
                    # Keep both hands in the same projected keyboard space.
                    def scale(xy):
                        return [round(xy[0]*posture.SX),round(xy[1]*posture.SY)]
                    rgba=rgba.resize(tuple(scale(rgba.size)),Image.BILINEAR)
                    if 'roots' in d:
                        # The pose solver is centred at the index MCP row.
                        base=d['roots'][1][1]
                        d['offset'][1]-=base
                        d['roots']=[scale((x,y-base)) for x,y in d['roots']]
                    else:
                        d['tip']=scale(d['tip'])
                    d['offset']=scale(d['offset'])
                alpha=np.asarray(rgba,dtype=np.uint32)[:,:,3]
                if k=='bluepalm':
                    # Keep edge antialiasing, shadows and the teacher's
                    # transparency. The player's solid shell can be copied.
                    alpha=np.where(alpha>=236,np.uint32(255),alpha)
                data=np.ascontiguousarray(pack(rgba).astype(np.uint32) | (((alpha+4)//8)<<16))
                data[alpha<4]=0
                runs=np.empty((rgba.height,16),np.int16)
                lib.compile565(data.ctypes.data,rgba.width,rgba.height,runs.ctypes.data)
                if k=='bluepalm':
                    solid=data.astype(np.uint16)
                    bands=np.empty((rgba.height,32),np.int16)
                    lib.prepare_palm565(data.ctypes.data,rgba.width,rgba.height,runs.ctypes.data,bands.ctypes.data)
                    d.update(solid=solid,bands=bands,solid_ptr=solid.ctypes.data,band_ptr=bands.ctypes.data)
                d.update(data=data,ptr=data.ctypes.data,w=rgba.width,h=rgba.height,
                         runs=runs,limits=runs.ctypes.data)
                yield k,d


class Screen:
    def __init__(self,score,source='SYNTHETIC INPUT'):
        self.steps=steps(score)
        self.notes=[n['note'] for n in self.steps]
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
        self.rows=np.zeros(H,np.uint32)
        self.row_ptr=self.rows.ctypes.data
        self.layers={}
        self.damage=[]
        self.header=self.scene=None
        self.static_rows=None
        self.tips={}
        self.wrist_offsets={}
        self.last_demo=self.last_player=None
        self.joints={}
        for k,tile in self.tiles.items():
            if 'tip' not in tile:continue
            side=16*((int(1.2*np.hypot(tile['w'],tile['h']))+22)//16)
            group=k.split('_')[0]
            if group not in self.joints or self.joints[group][0].shape[0]<side:
                self.joints[group]=[np.empty((side,side),np.uint32),np.empty(side*2,np.int32),None]
        # Four distinct groups cover the complete chord drill. Avoid
        # discarding the first group's cues on every subsequent round.
        self.cache={}
        for item in self.steps:
            if len(self.cache)>=16:break
            for pressure in (0.,.5,1.):
                self.background(keys(item),None,False,pressure)
            self.background(keys(item),None,True)
        self.background((),None,False)

    def stamp(self,x,y,tile):
        h,w=tile.shape
        self.bg[y:y+h,x:x+w]=tile
        self.pixels[y:y+h,x:x+w]=tile
        self.layers[x,y]=tile

    def blit(self,name,x,y,alpha=32,live=False):
        d=self.tiles[name]
        ox,oy=d['offset']
        if live and name=='bluepalm' and alpha==32:
            lib.palm565(self.ptr,d['ptr'],d['solid_ptr'],d['w'],d['h'],x+ox,y+oy,
                        d['band_ptr'],self.row_ptr)
            return
        lib.tile565(self.ptr if live else self.back,d['ptr'],d['w'],d['h'],x+ox,y+oy,
                    alpha,d['limits'],self.row_ptr if live else self.static_rows)

    def badge(self,role,finger,x,y,**kw):
        name=role+str(finger)
        self.blit(name,x-self.tiles[name]['w']//2,y,**kw)

    def illuminate(self,note,color):
        box=self.bounds[note]
        lib.light565(self.back,self.ids.ctypes.data,NOTES.index(note)+1,color,*box,self.static_rows)

    def hand(self,prefix,wrist,parts,live=False):
        opacity=max(p[-1] for p in parts.values())
        if prefix=='gold' and not live:
            opacity=17
        self.blit(prefix+'palm',*wrist,alpha=opacity,live=live)
        for name,x,y,dx,dy,alpha in posture.project_digits(self.tiles,prefix,wrist,parts):
            if not live and alpha<32:
                alpha=12
            tile=self.tiles[name]
            cache=self.joints[name.split('_')[0]]
            data,spans,old=cache
            cache[2]=(name,dx,dy)
            lib.joint565(self.ptr if live else self.back,tile['ptr'],tile['w'],tile['h'],
                         *tile['offset'],x,y,*tile['tip'],dx,dy,alpha,
                         self.row_ptr if live else self.static_rows,
                         data.ctypes.data,data.shape[0],spans.ctypes.data,old!=cache[2])

    def setup(self):
        for note,f in (('C4',2),('D4',3)):
            self.illuminate(note,GOLD if f==2 else GREEN)
            self.badge('aim' if f==2 else 'contact',f,*target(note))
        self.pixels[:]=self.bg
        self.layers[0,96]=self.bg[96:]

    def headings(self,code,note,finger,pos,quality,chord):
        state=(code,note,finger,pos,quality,chord)
        if self.layers and self.header==state:
            return
        self.header=state
        self.bg[:96]=self.base[:96]
        if len(chord)>1 and code not in ('done','stopped','fault'):
            self.blit('chord',30,46)
            for j,(pitch,digit) in enumerate(chord):
                self.blit('small'+pitch,98+66*j,46)
                self.badge('finger',digit,145+66*j,46)
        elif code not in ('done','stopped','fault'):
            self.blit('goal'+note,38,47)
            self.badge('finger',finger,173,48)
            self.blit('name'+str(finger),196,47)
        else:
            self.blit(code,38,48)
        i=pos+(code not in ('correct','lift2','lift3'))
        if (i<len(self.steps) and len(chord)<=2 and len(keys(self.steps[i]))<=2
                and code not in ('done','stopped','fault','paper')):
            # Preview every pitch in the upcoming attack. Previously only
            # the first note of a chord appeared after a single note.
            self.blit('next',290,48)
            x=350
            for j,(pitch,_) in enumerate(keys(self.steps[i])):
                if j:
                    self.blit('plus',x,48)
                    x+=self.tiles['plus']['w']
                name='small'+pitch
                self.blit(name,x,48)
                x+=self.tiles[name]['w']
        tag='demo' if not self.live else 'complete' if code=='done' else quality
        if code=='paper':
            tag='seeking'
        message='lost' if code=='untracked' and quality=='paused' else code
        if code=='stopped':
            tag,message='offline','resume'
        if code=='fault':
            tag,message='offline','check_camera'
        for k,y in ((tag,23),(message,61)):
            self.blit(k,1242-self.tiles[k]['w'],y)
        self.stamp(0,0,self.bg[:96,:480].view())
        self.stamp(960,0,self.bg[:96,960:].view())

    def summary(self,report):
        """Terminal display after the final flip. No font files are needed."""
        self.paint(('stopped',self.steps[0],{},None,None,0),{})
        self.bg[485:]=self.base[485:]
        self.blit('session',44,524)
        self.blit('summary_hint',1236-self.tiles['summary_hint']['w'],524)
        self.bg[555:557,48:1232]=0x8367
        for i,k in enumerate(('rounds','hits','wrong_notes','wrong_digits','unsynced','spread')):
            x=140+200*i
            if i:
                self.bg[582:677,x-100:x-99]=0x39c8
            self.blit(k,x-self.tiles[k]['w']//2,597)
            n=report[k]
            names=['count'+c for c in ('-' if n is None else str(round(n)))]
            if k=='spread' and n is not None:names.append('unit_ms')
            x-=sum(self.tiles[name]['w']-4 for name in names)//2
            for name in names:
                self.blit(name,x,658 if name=='unit_ms' else 651)
                x+=self.tiles[name]['w']-4
        self.stamp(0,485,self.bg[485:].view())
        return self.pixels

    def background(self,chord,played,correct,pressure=1.):
        key=chord,played,correct,pressure
        if key in self.cache:
            return self.cache[key]
        frame=self.base.copy()
        damage=np.zeros(H,np.uint32)
        if chord:
            self.back=frame.ctypes.data
            self.static_rows=damage.ctypes.data
            for note,f in chord:
                self.illuminate(note,GREEN if correct else GOLD)
            if played and not correct:
                self.illuminate(played,RED)
            if pressure is not None:
                self.hand('gold',*posture.teacher(chord,pressure))
                for note,f in chord:
                    x,y=posture.strike(note,f)
                    self.badge('match' if correct else 'aim',f,x,max(131,y-63))
            self.back=self.bg.ctypes.data
            self.static_rows=None
        if len(self.cache)>=18:
            del self.cache[next(iter(self.cache))]
        self.cache[key]=(key,frame,damage)
        return self.cache[key]

    @staticmethod
    def changes(a,b):
        if a is b:return None
        if a is None:return b[2]
        return a[2]|b[2]

    def player(self,points,hit,code,chord,passed):
        if not points:
            self.wrist_offsets.clear()
            return
        self.hand('blue',*posture.player(points,self.tips,self.wrist_offsets),live=True)
        if code not in ('done','paper','fault','stopped'):
            for pitch,digit in chord:
                x,y=posture.strike(pitch,digit)
                self.blit('passed' if passed else 'target',x-34,max(131,y-63),live=True)
        # Keep the ID on the actual pad projection. A target ring or a
        # neighbouring mesh must never paint over its measured finger ID.
        for n,(_,_,_,_,alpha,observed) in points.items():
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

    def restore(self,scene):
        diff=self.changes(self.scene if self.layers else None,scene)
        lib.copy565(self.ptr,scene[1].ctypes.data,self.row_ptr,
                    diff.ctypes.data if diff is not None else None,None,0)
        self.scene=scene
        self.rows.fill(0)
        self.damage.clear()

    def demonstrate(self,pose):
        self.last_player=None
        if self.last_demo==pose:
            return self.pixels
        self.last_demo=pose
        pos,chord,held,wrist,parts=pose
        self.restore(self.background(held,None,False,None))
        self.headings('watch',*chord[0],pos,'demo',chord)
        self.hand('gold',wrist,parts,True)
        for note,f in held or chord:
            x,y=posture.strike(note,f)
            self.badge('aim',f,x,max(131,y-63),live=True)
        return self.pixels

    def paint(self,state,anchor=None):
        self.last_demo=None
        code,goal,hit,angles,visible,pos=state
        passed=code in ('correct','lift2','lift3')
        note,f=goal['note'],goal['finger']
        chord=keys(goal)
        scene=(self.background((),None,False) if code in ('done','paper','stopped','fault') else
               self.background(chord,hit.get('note') if code.startswith('wrong') else None,
                               passed,goal.get('pressure',1.)))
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
        self.tips={n:fingertip(*p[:3]) for n,p in points.items()}
        # A new measurement can quantize to the same screen pose. Reuse
        # these pixels only, after the contact and lesson logic has run.
        pose=(scene[0],code,chord,pos,hit.get('finger'),self.tips,
              tuple((k,v[3],v[4],v[5]) for k,v in points.items()))
        if self.layers and pose==self.last_player:
            return self.pixels
        self.last_player=pose
        self.restore(scene)
        quality='live' if sum(p[-1] for p in points.values())==2 else 'hold' if len(points)==2 else 'paused'
        self.headings(code,note,f,pos,quality,chord)
        self.player(points,hit,code,chord,passed)
        return self.pixels
