"""Print at 100% on opaque matte A4 label stock. Millimetres in the keyboard basis."""
import os
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from key_layout import BLACK_CENTERS, BLACK_FRONT, BLACK_WIDTH, TARGETS, WHITE, WHITE_STRIKE, PITCH, DEPTH

OUT = Path(__file__).resolve().parent/'output/pdf/PianoMotion-Mat-A4.pdf'
X, Y = 21., 120.
RECT = (X-12, Y-12, 192, 144)


def make(path):
    pdfmetrics.registerFont(TTFont('Body', os.environ.get('PIANO_CJK','C:/Windows/Fonts/msyh.ttc'),subfontIndex=0))
    c = Canvas(str(path),pagesize=A4,invariant=1)
    c.setTitle('PianoMotion | Practice mat • 1:1 test decals')
    def text(x,y,s,sz=10,font='Body',gray=.12,align='left'):
        c.setFillGray(gray)
        c.setFont(font,sz)
        {'left':c.drawString,'right':c.drawRightString,'center':c.drawCentredString}[align](x*mm,y*mm,s)
    def box(x,y,w,h,g=0.,r=0.):
        c.setFillGray(g)
        c.roundRect(x*mm,y*mm,w*mm,h*mm,r*mm,stroke=0,fill=1)
    def line(x,y,u,v,g=.12,w=.3):
        c.setStrokeGray(g)
        c.setLineWidth(w*mm)
        c.line(x*mm,y*mm,u*mm,v*mm)
    def ring(x,y):
        c.setFillGray(1)
        c.circle(x*mm,y*mm,5.3*mm,stroke=0,fill=1)
        c.setStrokeGray(0)
        c.setLineWidth(.4*mm)
        c.circle(x*mm,y*mm,2.2*mm)
        line(x-3.2,y,x+3.2,y,0,.2)
        line(x,y-3.2,x,y+3.2,0,.2)
        c.setFillGray(0)
        c.circle(x*mm,y*mm,.46*mm,stroke=0,fill=1)
    bold = 'Helvetica-Bold'
    for i,h in enumerate((4,6,3,5,4)):
        box(11+1.6*i,282-h*.5,1,h)
    text(22,280,'PianoMotion',16,bold)
    text(199,280,'双手练习  /  桌垫试贴样张',11,align='right')
    line(11,275,199,275)
    text(11,266,'01    整片覆盖贴',14)
    text(199,266,'沿虚线裁成 192 × 144 mm。A、B 靠近演奏者，C、D 远离演奏者。',9,align='right')
    c.setDash(2*mm,1.5*mm)
    c.setStrokeGray(.62)
    c.setLineWidth(.18*mm)
    c.rect(*(v*mm for v in RECT),stroke=1,fill=0)
    c.setDash()
    text(105,Y+DEPTH+5.5,'P I A N O M O T I O N',10,bold,.35,'center')
    box(X,Y,168,120,.1)
    for i,note in enumerate(WHITE):
        left=X+i*PITCH
        x=left+.5*PITCH
        box(left+.25,Y+.35,PITCH-.50,DEPTH-.7,.7,1)
        box(left+.25,Y+2.1,PITCH-.50,DEPTH-2.5,1,.9)
        line(left+.55,Y+DEPTH-1.5,left+PITCH-.55,Y+DEPTH-1.5,.88,1.6)
        box(x-2.5,Y+WHITE_STRIKE-.35,5,.7,.48,.34)
        text(x,Y+12,note,16,bold,.10,'center')
        text(x,Y+6.7,('Do','Re','Mi','Fa','Sol','La','Si')[i],9,'Helvetica',.32,'center')
    for mid in BLACK_CENTERS:
        x,y=X+mid-BLACK_WIDTH*.5,Y+BLACK_FRONT
        box(x+.65,y-1,BLACK_WIDTH+.2,DEPTH-BLACK_FRONT,.65,.8)
        box(x,y,BLACK_WIDTH,DEPTH-BLACK_FRONT,.015,.7)
        box(x+.7,y+3,BLACK_WIDTH-1.4,DEPTH-BLACK_FRONT-3.4,.105,.45)
        line(x+1,y+3,x+BLACK_WIDTH-1,y+3,.46,.3)
    for (x,y),k,(dx,dy) in zip(TARGETS,'ABCDEF',[(-5,-6),(5,-6),(5,5),(-5,5),(-1.5,6.8),(2,6.8)]):
        ring(X+x,Y+y)
        text(X+x+dx,Y+y+dy,k,9,bold,int(k in 'EF'),'center')
    text(105,Y-7.6,'左中指  C4       左食指  D4                          右食指  G4       右中指  A4',10,'Body',.22,'center')
    text(11,96,'02    单独定位贴',14)
    text(199,96,'仅在原琴键尺寸与布局已核对时使用。六枚相同，保留白色边缘。',9,align='right')
    for i,k in enumerate('ABCDEF'):
        x=25+32*i
        c.setDash(1.2*mm,.9*mm)
        c.setLineWidth(.14*mm)
        c.setStrokeGray(.65)
        c.rect((x-6)*mm,74*mm,12*mm,12*mm)
        c.setDash()
        ring(x,80)
        text(x,68.5,k,10,bold,.13,'center')
    text(11,58,'单独贴点请按实测键宽和键深换算。下列坐标仅适用于 136 × 112 mm 试验区，单位为毫米。',10)
    for i,(k,(x,y)) in enumerate(zip('ABCDEF',TARGETS)):
        text(25+32*i,51,'%s   %g, %g'%(k,round(x*136/168,1),round(y*112/120,1)),10,bold,.15,'center')
    line(11,45,199,45,.72,.25)
    text(11,37,'打印校验',11)
    text(199,37,'A4 纵向  /  实际大小 100%  /  禁止适应页面  /  哑光、不透底',9,align='right')
    line(11,21,111,21)
    for i in range(11):
        line(11+i*10,21,11+i*10,21+(5 if i%5==0 else 2.5),.07,.25)
    for x,s,align in [(11,'0','left'),(61,'50','center'),(111,'100 mm','right')]:
        text(x,14,s,9,bold,.12,align)
    text(199,24,'整片覆盖贴的 A 到 B 为 168 mm，A 到 D 为 120 mm。',9,align='right')
    text(199,17,'两套贴法任选其一。第二页可模拟原垫键距。',9,align='right')
    c.showPage()
    text(14,277,'PianoMotion',16,bold)
    text(196,277,'桌垫预演  /  原键距模拟',11,align='right')
    line(14,271,196,271)
    text(14,257,'买前先试手感',18)
    text(14,246,'按商品正视图估算。请在 A4 上以 100% 打印，实测到货尺寸后再贴定位点。',10)
    text(14,238,'从左数第三个 C 起取连续七个白键。以下仅模拟这段，圆环已按比例排好。',10)
    x0,y0,w,h=37.,101.,136.,112.
    p=w/7.
    text(105,224,'远端',10,'Body',.34,'center')
    for i in range(8):
        line(x0+i*p,y0,x0+i*p,y0+h,.10,.43)
    for y in [y0,y0+h]:
        line(x0,y,x0+w,y,.10,.43)
    for i,k in enumerate(WHITE):
        x=x0+(i+.5)*p
        text(x,y0-11,k,13,bold,.12,'center')
        box(x-2.5,y0+27.65,5,.7,.5,.32)
    for i in (1,2,4,5,6):
        box(x0+i*p-5,y0+43,10,69,.01)
    for (x,y),k,(dx,dy) in zip(TARGETS,'ABCDEF',[(-6,-6),(6,-6),(6,5),(-6,5),(0,6.7),(0,6.7)]):
        xx,yy=x0+x*w/168,y0+y*h/120
        ring(xx,yy)
        text(xx+dx,yy+dy,k,9,bold,int(k in 'EF'),'center')
    text(105,78,'左中指  C4       左食指  D4                右食指  G4       右中指  A4',10,'Body',.2,'center')
    line(14,68,196,68,.72,.25)
    text(14,58,'只适用于本页样张',11)
    text(14,49,'A 到 B 应为 136 mm，A 到 D 应为 112 mm。板端用手动尺寸标定，勿套用第一页的参数。',10)
    text(14,41,'A 为左下角，圆心坐标向右、向远端增加。实物有差异时，以实测宽深为准。',10)
    line(14,23,114,23)
    for i in range(11):
        line(14+i*10,23,14+i*10,23+(5 if i%5==0 else 2.5),.07,.25)
    for x,s,align in [(14,'0','left'),(64,'50','center'),(114,'100 mm','right')]:
        text(x,16,s,9,bold,.12,align)
    text(196,19,'七白五黑    /    估算白键宽 19.43 mm',10,align='right')
    c.showPage()
    c.save()


if __name__ == '__main__':
    OUT.parent.mkdir(exist_ok=True,parents=True)
    make(OUT)
    print(OUT)
