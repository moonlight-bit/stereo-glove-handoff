"""1280x720 RGB565 in ordinary RAM. Text and keys are rasterized only at startup."""
import ctypes as ct
import numpy as np
from PIL import Image, ImageDraw
from piano import lib, D, I
from key_layout import NOTES, WHITE
from teaching_view import (txt, INK, PANEL, GOLD, TEAL, GREEN, RED, MUTED, TEXT,
                           keybed, key_target, KEY_W, KEY_TOP, KEY_H)

W,H=1280,720
U16=ct.POINTER(ct.c_uint16)
lib.render_hand565.argtypes=[U16,I,I,I,I,D,D,ct.POINTER(I)]
lib.render_hand565.restype=I
MESSAGES={
    'ready': ('Follow the gold hand','Match the highlighted key and finger.',GOLD),
    'release': ('Play one note at a time','Release both keys before trying the next note.',MUTED),
    'wrong_finger': ('Right note, wrong finger','Keep the note. Match the number on the gold hand.',RED),
    'wrong_key': ('Try the gold key','Lift your finger, then play the highlighted note.',RED),
    'correct': ('Correct note and finger','Release the key before the next stroke.',GREEN),
    'untracked': ('Tracking paused','Lift both fingers to resume. No score for missing data.',MUTED),
    'done': ('Exercise complete','You played every note with the requested finger.',GREEN),
}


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


def stock(source):
    im=Image.new('RGB',(W,H),INK)
    d=ImageDraw.Draw(im)
    for i,l in enumerate((18,29,23,31,16)):
        d.rectangle((50+i*7,47-l//2,53+i*7,47+l//2),fill=TEAL)
    txt(d,100,29,'PianoMotion',26)
    txt(d,1233,36,'ACZ7015     /     RGB565     /     '+source,15,MUTED,True,1)
    d.line((48,79,1232,79),fill='#28415e',width=2)
    for x,tint,name in ((48,GOLD,'DEMONSTRATION'),(654,TEAL,'PLAYER')):
        d.rectangle((x,211,x+578,643),fill=PANEL)
        d.rectangle((x,211,x+578,214),fill=tint)
        txt(d,x+22,231,name,17,tint)
    txt(d,48,667,'2   Index      3   Middle',16,TEXT)
    txt(d,1231,667,'Guided practice      /      C4 - B4',16,MUTED,False,1)
    return pack(im)


class Screen:
    """A reusable surface. The caller owns any retained copy and the timing of scanout."""
    def __init__(self,score,source='SYNTHETIC INPUT'):
        self.notes=[n['note'] for n in score['notes']]
        self.bg=stock(source)
        self.pixels=self.bg.copy(order='C')
        self.ptr=self.pixels.ctypes.data_as(U16)
        self.dirty=(I*4)()
        self.damage=[]
        self.layers={}
        self.banner={}
        for status,(head,sub,color) in MESSAGES.items():
            im=Image.new('RGB',(825,107),INK)
            d=ImageDraw.Draw(im)
            txt(d,0,5,head,35,color)
            txt(d,2,61,sub,20,TEXT,False)
            self.banner[status]=pack(im)
        # A black key straddles two columns. Precompose both halves, retaining
        # only changed tiles, so switching highlights leaves no stale pixels.
        def columns(image):
            return np.hsplit(pack(image),len(WHITE))
        neutral=columns(keybed())
        self.keys={None:neutral}
        for note in NOTES:
            for color in (GOLD,RED,GREEN):
                lit=columns(keybed(note,color))
                self.keys[note,color]=[a if np.array_equal(a,b) else b.copy()
                                       for a,b in zip(neutral,lit)]
        self.chip={(note,c):label(106,60,note,24,MUTED if c==PANEL else INK,c,53,13,.5)
                   for note in NOTES for c in (TEAL,GOLD,PANEL)}
        self.chip[None,PANEL]=label(106,60,'',18,MUTED,INK,0,0)
        self.badge={(i,f):label(18,24,str(f),19,INK,c,9,0,.5)
                    for i,c in enumerate((GOLD,TEAL)) for f in (2,3)}
        self.name={(note,f):label(270,43,note+'   /   '+desc,21,TEXT,PANEL,268,5,1)
                   for note in NOTES for f,desc in ((2,'INDEX  2'),(3,'MIDDLE  3'))}
        for tag in ('NO SCORE','HOVER','FINISHED'):
            self.name[tag]=label(270,43,tag,19,MUTED,PANEL,268,7,1)

    def stamp(self,x,y,tile):
        if self.layers.get((x,y)) is tile:
            return
        h,w=tile.shape
        self.bg[y:y+h,x:x+w]=tile
        self.pixels[y:y+h,x:x+w]=tile
        self.layers[x,y]=tile

    def hand(self,role,finger,x,y,angles):
        if not lib.render_hand565(self.ptr,role,finger,x,y,angles[0],angles[1],self.dirty):
            raise ValueError('Invalid pose')
        a,b,c,d=self.dirty
        self.damage.append((a,b,c,d))
        self.pixels[y-12:y+12,x-9:x+9]=self.badge[role,finger]

    def paint(self,state,anchor=None):
        """Anchor, when supplied, is in fractional key units and normalized key depth."""
        code,goal,hit,angles,visible,pos=state
        for a,b,c,d in self.damage:
            self.pixels[b:d,a:c]=self.bg[b:d,a:c]
        self.damage.clear()
        self.stamp(48,88,self.banner[code])
        start=max(0,min(pos-1,len(self.notes)-3))
        for j in range(3):
            i=j+start
            chip=(self.notes[i],TEAL if i<pos else GOLD if i==pos else PANEL) if i<len(self.notes) else (None,PANEL)
            self.stamp(891+j*117,109,self.chip[chip])
        target,gf=goal['note'],goal['finger']
        note,f=hit.get('note'),hit.get('finger')
        left=(target,gf) if code!='done' else 'FINISHED'
        right=(note,f) if note else ('NO SCORE' if code in ('untracked','release') else 'HOVER')
        if code=='done':right='FINISHED'
        self.stamp(336,221,self.name[left])
        self.stamp(942,221,self.name[right])
        goal_key=(target,GOLD) if code!='done' else None
        player_key=(note,GREEN if code=='correct' else RED) if note else None
        for origin,selection in ((71,goal_key),(677,player_key)):
            for i,tile in enumerate(self.keys[selection]):
                self.stamp(origin+i*KEY_W,KEY_TOP,tile)
        if code!='done':
            x,y=key_target(target)
            self.hand(0,gf,71+x,y,(27. if gf==2 else 0.,27. if gf==3 else 0.))
        if code not in ('untracked','release','done') and visible=={2,3}:
            active=f or gf
            if anchor is None:
                dx,y=key_target(note or target)
                x=677+dx
            else:
                x=round(677+KEY_W*max(0.,min(len(WHITE),anchor[0])))
                y=KEY_TOP+round(KEY_H*(1.-max(0.,min(1.,anchor[1]))))
            self.hand(1,active,x,y,angles)
        return self.pixels
