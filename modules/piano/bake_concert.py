"""Offline instrument artwork. Rebuild on Windows with Pillow and NumPy. No board dependency."""
from pathlib import Path
import numpy as np
from PIL import Image, ImageFont, ImageDraw, ImageFilter
from key_layout import WHITE, PITCH, BLACK_CENTERS, BLACK_FRONT, BLACK_WIDTH, DEPTH
from concert import FRONT, REAR, LIFT, NEAR_PITCH, FAR_PITCH, project

OUT=Path(__file__).resolve().parent/'concert'
S=3
W,H=1280,720
rng=np.random.default_rng(5931)


def g(x,width):
    return np.exp(-(x/width)**2)


def sat(v):
    return np.clip(v,0.,1.)


def inside(x,length,soft=1.):
    return sat((length-abs(x))/soft+.5)


def contour(dx,dy,r=3):
    # Positive inside a rectangular surface, with filleted corners.
    return np.maximum(np.minimum(dx,dy)-r,0)+r-np.hypot(np.maximum(r-dx,0),np.maximum(r-dy,0))


def piano():
    x=np.arange(W*S,dtype='f')[None,:]/S
    y=np.arange(H*S,dtype='f')[:,None]/S
    p=NEAR_PITCH+(FAR_PITCH-NEAR_PITCH)*((y-FRONT)/(REAR-FRONT))
    u=(x-640)/p+3.5
    # A window, its vertical mullions, and a warm fill light in the fallboard varnish.
    def window(t):
        return (inside(t,144,29)-.9*inside(t-53,8,12)-.94*inside(t+48,8,12))
    side=sat(abs(x-615)/670)
    win=window(x+y*.87-194)*g(y-6,94)
    lamp=g(x-.35*y-1090,132)
    val=10+win*20+lamp*10+7*g(x-508,390)+12*g(y,35)-8*g(y-94,18)
    image=np.stack((val*.92+lamp*5,val,val*1.1+win*2),axis=-1)
    ids=np.zeros((H*S,W*S),np.uint8)

    def surface(a,r,b,c,n=0):
        for k,v in enumerate((r,b,c)):
            layer=image[:,:,k]
            layer+=a*(v-layer)
        if n:
            ids[a>.5]=n

    def grey(a,v):
        surface(a,v*1.012,v,v*.961)

    # Moulded lip and thin polished brass inlay. Felt remains visible in each gap.
    glint=64+140*g(x-330,240)+155*g(x-897,142)+63*g(x-1188,31)
    surface(inside(y-97,1.15),glint,glint*.77,glint*.44)
    grey(inside(y-108,8),6+22*g(y-101,2)+22*g(y-113,1)+7*win)
    felt=(93+37*g(y-120,3)+rng.standard_normal((H*S,W*S)).astype('f')*13)*(1-.22*side)
    surface(inside(y-122,6),felt,felt*.117,felt*.156)
    # Below the keyboard, reverse the fronts into a polished, near-black keyslip.
    m=3.5+(x-640)/(NEAR_PITCH+.013*np.maximum(y-FRONT,0))
    gap=np.minimum(m%1,1-m%1)*NEAR_PITCH
    foot=7+14*g(y-456,38)+14*g(y-474,2)+9*g(y-469,8)+9*lamp
    foot+=g(y-462,22)*sat(gap/6.)*29+g(y-493,9)*(lamp*11+11*window(x-230))
    foot+=sat((y-494)/25)*(7+8*glint/240+6*g(y-510,70)-12*side)
    grey(sat(y-125),foot)
    # Individual porcelain caps with moulded front lips and ivory-grain sides.
    seam=np.minimum(u%1,1-u%1)*p
    seed=np.array([.965,1.,.99,1.003,.98,1.,.99,1.,.98,1.],dtype='f')[(np.floor(u).astype(int)+1)%10]
    low=FRONT+(seed-1.)*43
    frontdist=contour(gap-1.45, np.minimum(450-y,y-FRONT+9),4.)
    gl=g(x-325,375)+.4*g(x-974,111)
    fv=122+29*gl+19*g(y-423,25)-43*g(y-404,6)-43*g(y-452,6)
    fv=(fv+27*g(frontdist-2,1.4)-49*g(frontdist,1.5)+28*g(y-446,2))
    surface(inside(y-423,35),6,5,5)
    grey(sat(frontdist*S+.4),fv)
    # Lacquered key surfaces. Specular bevels on both sides separate the keys.
    rim=contour(seam-1.14,np.minimum(y-REAR,low-y),4)
    left=u%1<.5
    soft=g(low-y-2,2.5)
    v=216+23*gl+13*window(x-.37*y-54)+6*lamp-7*side
    v=v+11*g(y-422,137)-17*g(y-170,119)-40*g(y-REAR,15)-62*g(y-REAR,3.8)
    v=v+soft*21+g(rim-2.5,1.3)*np.where(left,21.,8.).astype('f')-g(rim,1.05)*53
    v=v-12*g(seam-1,4)+4*g((u%1)-.21,.23)
    v=v*seed
    # Indirect light, cast shadows, and the dark cavity beneath raised accidentals.
    sharps=[c/PITCH for c in BLACK_CENTERS]
    end=project(0,BLACK_FRONT/DEPTH)[1]
    j=.5*BLACK_WIDTH/PITCH
    # Adjacent octaves are visual context only. IDs remain 1..12.
    sharps += [c+d for d in (-7,7) for c in sharps if -4.4<c+d<11.4]
    v*=1-.40*sat(np.maximum(-u,u-7)*.9)
    for c in sharps:
        dx=(u-c)*p
        dist=contour((j*p)-abs(dx-9),end-y+7,6)
        v-=g(np.minimum(0,dist),20)*44
        v-=g(np.minimum(0,contour(j*p-abs(dx-2),end-y,5)),5)*59
        v-=g(np.minimum(0,contour(j*p-abs(dx-23),end-y+7,6)),8)*28
        rim=np.minimum(rim,np.maximum(abs(dx)-j*p-1.4,y-end-1.7))
    grey(sat(rim*S+.5),v)
    ids[(rim>=0)&(u>=0)&(u<7)]=np.uint8(u[(rim>=0)&(u>=0)&(u<7)])+1
    # Glossy black key shells. The shoulder narrows toward the crown.
    for i,c in enumerate(sharps):
        a=round(640+(c-3.5)*NEAR_PITCH)
        l=max(0,a-198)*S
        r=min(W,a+198)*S
        xx=x[:,l:r]
        dx=xx-640-(c-3.5)*p
        k=dx/(j*p)
        crown=end-LIFT-8
        taper=sat((end-y)/34)
        base=contour(j*p-abs(dx),np.minimum(y-101,end-y),5)
        top=contour(j*p-5-abs(dx),np.minimum(y-101,crown-y),4)
        face=contour(j*p-5*taper-abs(dx),np.minimum(y-101,end-y),5)
        color=8+7*g(k+.38,.51)+12*g(k+.58,.11)-8*g(y-end,5)
        color+=g(face-2,1.4)*np.where(dx<0,35,12)+g(y-end+5,1.6)*5+g(y-crown-7,4)*6
        color+=19*g(k-.9,.052)
        ref=window(xx+y*.9-448)
        key=21+13*g(k+.53,.62)+4*g(k+.25,.18)+g(y-189,93)*6-16*g(y-105,14)
        key+=ref*17+18*g(y+xx*.24-414,26)+28*g(top-2,1.44)+19*g(k+.6,.21)*g(y-168,64)
        key+=g(top-1.3,.78)*np.where(k<0,52,28)+43*g(k+.779,.038)
        key+=g(y-crown+2,1.25)*(44+47*g(k+.5,.56))-9*g(top,1.1)
        t=sat(top+.45)
        mask=sat(face*S+.55)
        tone=(1-t)*color+t*key
        for b,f in enumerate((.91,.964,1.07)):
            part=image[:,l:r,b]
            part*=1-sat(base+.5)*.68
            part+=mask*(tone*f-part)
        ids[:,l:r][mask>.5]=i+8 if i<5 else 0
    image*=1-.15*side[:,:,None]**3
    image+=rng.standard_normal((S*H,S*W,1)).astype('f')*1.73
    return Image.fromarray(np.clip(image,0,255).astype('uint8')), Image.fromarray(ids)


def font(name,n):
    return ImageFont.truetype('C:/Windows/Fonts/'+name,round(n*S))


def emboss(im):
    # Engraved maker's mark. A lyre above a letterspaced serif wordmark.
    mask=Image.new('L',im.size,0)
    d=ImageDraw.Draw(mask)
    def xy(a,b):
        return (int(S*(640+a)),int(S*b))
    for sign in (-1,1):
        pts=[(sign*a,b) for a,b in [(9,16),(15,13),(17,16),(15,20),(13,20),(13,27),(11,31),(7,34),(0,35)]]
        d.line([xy(a,b) for a,b in pts],fill=255,width=2*S,joint='curve')
        d.ellipse((*xy(sign*15-2,13),*xy(sign*15+2,17)),255)
    for a in range(-8,10,4):
        d.line([xy(a,21),xy(a,34-abs(a)*.15)],255,S)
    for b,w in ((20,13),(37,8)):
        d.line([xy(-w,b),xy(w,b)],255,2*S)
    word='PIANOMOTION'
    f=font('times.ttf',32)
    widths=[f.getlength(c)+4*S for c in word]
    x=640*S-sum(widths)/2+2*S
    for c,length in zip(word,widths):
        d.text((x,77*S),c,font=f,anchor='ls',fill=255)
        x+=length
    gold=Image.new('RGB',im.size)
    d=ImageDraw.Draw(gold)
    for i in range(90*S):
        y=i/S
        v=int(187+68*np.cos((y-59)*.18))
        d.line((0,i,1280*S,i),(v,int(v*.858),int(v*.586)))
    im.paste((0,0,0),box=(0,2*S),mask=mask.filter(ImageFilter.GaussianBlur(1.4*S)))
    im.paste(gold,(0,0),mask)
    # Fine legends engraved in the white key fronts, below the playing surface.
    d=ImageDraw.Draw(im)
    for i,note in enumerate(WHITE):
        x=round(S*(640+(i-3)*NEAR_PITCH))
        for off,color in ((1,'#cdc6b8'),(0,'#494847')):
            d.text((x,(426+off)*S),note,font=font('times.ttf',20),anchor='mm',fill=color)


def glyphs():
    """Pre-render the small Chinese vocabulary. No font files or text engine on the board."""
    import json
    from key_layout import NOTES
    gold='#ffda8b'
    jade='#6eede1'
    ivory='#f7f4ed'
    red='#ff9685'
    muted='#bcbbba'
    tiles={}
    def word(k,s,n,color,face='msyh.ttc'):
        f=font(face,n)
        w=round(f.getlength(s)/S)+6
        im=Image.new('RGBA',(S*w,60*S))
        d=ImageDraw.Draw(im)
        d.text((3*S,30*S),s,font=f,fill=color,anchor='lm')
        tiles[k]=im.resize((w,60),Image.Resampling.LANCZOS)
    for k,c,s in [('ready',ivory,'跟随金色指尖'),('release',gold,'请逐个按键'),
                  ('correct',jade,'正确，抬指继续'),('done',jade,'练习完成'),
                  ('untracked',gold,'请抬起两指'),('lost',gold,'请让贴纸朝向相机'),
                  ('wrong_key',red,'请按金色琴键'),('wrong_finger',red,'音对了，请换指')]:
        word(k,s,24,c,'msyhbd.ttc')
    for i in range(1,6):
        word('name'+str(i),('拇指','食指','中指','无名指','小指')[i-1],24,ivory,'msyhbd.ttc')
    for n in NOTES:
        word('goal'+n,n,50,gold,'times.ttf')
        word('small'+n,n,23,muted,'times.ttf')
    word('together','请同时落键',24,gold,'msyhbd.ttc')
    word('lift2','已通过，请抬高食指',24,jade,'msyhbd.ttc')
    word('lift3','已通过，请抬高中指',24,jade,'msyhbd.ttc')
    word('chord','和弦',24,ivory,'msyhbd.ttc')
    word('watch','指法示范',24,ivory,'msyhbd.ttc')
    word('next','下一音',17,muted)
    word('live','实 时 跟 随',16,jade)
    word('demo','模 拟 演 示',16,gold)
    word('hold','短 暂 遮 挡',16,gold)
    word('paused','追 踪 暂 停',16,muted)
    word('complete','全 部 通 过',16,jade)
    word('seeking','纸 面 定 位 中',16,gold)
    word('paper','请露出纸上圆环',24,ivory,'msyhbd.ttc')
    word('stopped','本次练习已结束',24,ivory,'msyhbd.ttc')
    word('fault','双目采集中断',24,red,'msyhbd.ttc')
    word('check_camera','请检查相机与采集日志',24,gold,'msyhbd.ttc')
    word('offline','采 集 已 停 止',16,muted)
    word('resume','请重新启动练习',24,gold,'msyhbd.ttc')
    word('session','练习小结',27,gold,'msyhbd.ttc')
    word('summary_hint','只统计可判定的动作，双音按一步计',17,muted)
    for k,title in [('rounds','完成轮数'),('hits','正确步数'),('wrong_notes','错键'),
                    ('wrong_digits','错指'),('unsynced','双音未同步'),('spread','双音平均时差')]:
        word(k,title,19,ivory)
    for n in '0123456789-':
        word('count'+n,n,40,ivory,'arialbd.ttf')
    word('unit_ms','ms',18,muted,'arial.ttf')
    word('plus','+',20,muted,'arialbd.ttf')
    for role,c,bg,r in [('aim',gold,'#764512',22),('contact',jade,'#0a444c',15),
                        ('wait',muted,'#424648',13),('finger',gold,'#252322',15),
                        ('match',jade,'#085948',22),('miss',red,'#7b2319',15)]:
        for i in range(1,6):
            w=2*(r+12)
            im=Image.new('RGBA',(S*w,S*w))
            d=ImageDraw.Draw(im)
            def circle(radius,**kwargs):
                a=(w//2-radius)*S
                d.ellipse((a,a,w*S-a,w*S-a),**kwargs)
            if r==22:
                circle(31,outline=bg,width=S)
                circle(30,outline=c,width=3*S)
            circle(r,outline=c,width=2*S,fill=bg)
            d.text((w*S//2,w*S//2-S),str(i),font=font('arialbd.ttf',r*1.18),anchor='mm',fill='#ffffff')
            tiles[role+str(i)]=im.resize((w,w),Image.Resampling.LANCZOS)
    for name,color in [('target',gold),('passed',jade)]:
        im=Image.new('RGBA',(68*S,68*S))
        d=ImageDraw.Draw(im)
        d.ellipse((3*S,3*S,65*S,65*S),outline='#795425',width=4*S)
        d.ellipse((4*S,4*S,64*S,64*S),outline=color,width=2*S)
        tiles[name]=im.resize((68,68),Image.Resampling.LANCZOS)
    sheet=Image.new('RGBA',(max(im.width for im in tiles.values()),sum(im.height for im in tiles.values())))
    data={}
    y=0
    for name,im in tiles.items():
        sheet.paste(im,(0,y))
        data[name]=dict(box=[0,y,im.width,y+im.height],offset=[0,-im.height//2])
        y+=im.height
    sheet.save(OUT/'glyphs.png')
    (OUT/'glyphs.json').write_bytes((json.dumps(data,indent=2)+'\n').encode('utf8'))


if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    glyphs()
    im,ids=piano()
    emboss(im)
    im.resize((W,H),Image.Resampling.LANCZOS).save(OUT/'grand.png')
    ids.resize((W,H),Image.Resampling.NEAREST).save(OUT/'keys.png')
