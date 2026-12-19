"""Generate a monochrome A4 calibration sheet at 1:1 scale on the development PC."""
from pathlib import Path
import os
from reportlab.lib.units import mm
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

out=Path('output/pdf/PianoMotion-A4.pdf')
out.parent.mkdir(exist_ok=True,parents=True)
pdfmetrics.registerFont(TTFont('Body',os.environ.get('PIANO_CJK','C:/Windows/Fonts/msyh.ttc'),subfontIndex=0))
c=Canvas(str(out),pagesize=A4)
c.setTitle('PianoMotion | C4 - B4')
def line(x,y,u,v,weight=.3):
    c.setLineWidth(weight*mm)
    c.line(x*mm,y*mm,u*mm,v*mm)
def text(x,y,s,size=10,font='Body',align='left'):
    c.setFont(font,size)
    {'left':c.drawString,'center':c.drawCentredString,'right':c.drawRightString}[align](x*mm,y*mm,s)
def target(x,y):
    c.setFillGray(1)
    c.circle(x*mm,y*mm,2.75*mm,stroke=0,fill=1)
    c.setFillGray(0)
    c.setLineWidth(.4*mm)
    c.circle(x*mm,y*mm,2.2*mm)
    line(x-3.2,y,x+3.2,y,.2)
    line(x,y-3.2,x,y+3.2,.2)
    c.circle(x*mm,y*mm,.46*mm,stroke=0,fill=1)

text(21,276,'PIANO MOTION     /     01',11,'Helvetica-Bold')
text(189,276,'双指实验     C4 - B4',10,align='right')
line(21,271,189,271,.5)
text(21,257,'七白键定位与指法练习',19)
text(21,247,'A4 纵向，按实际大小（100%）打印，关闭缩放。先用直尺复核下方标尺。')
text(21,238,'将纸张平铺固定。用 A、B、C、D 四个十字中心定位，E、F 两点仅作误差检查。')
text(105,219,'远端',9,align='center')
for j in range(8):
    line(21+24*j,88,21+24*j,208,.35 if j in (0,7) else .23)
    if j<7:
        text(33+24*j,194,'CDEFGAB'[j]+'4',14,'Helvetica-Bold','center')
        line(33+24*j,122,33+24*j,126,.16)
        line(31+24*j,124,35+24*j,124,.16)
for y in (88,208):line(21,y,189,y,.35)
for x,y,label,dx,dy in [(21,88,'A',-5,-6),(189,88,'B',5,-6),(189,208,'C',5,5),
                       (21,208,'D',-5,5),(45,158,'E',-5,4),(165,148,'F',5,4)]:
    target(x,y)
    text(x+dx,y+dy,label,10,'Helvetica-Bold','center')
text(105,80,'近端   /   演奏者一侧',9,align='center')
text(21,67,'参考尺寸',11)
text(21,59,'每键宽 24 mm，键深 120 mm，总宽 168 mm。A 点为原点，向右为 X，向远端为 Y。',9)
text(21,51,'检查点 E (24, 70) mm     F (144, 60) mm。小十字仅提示落指区域，不用于定位。',9)
text(21,39,'练习   /   食指弹 C4，中指弹 D4，食指回到 C4。按住后完整抬指，再弹下一个音。',9)
line(21,22,121,22,.35)
for j in range(11):line(21+10*j,22,21+10*j,22+(4 if j%5==0 else 2),.25)
text(21,16,'0',8,'Helvetica')
text(121,16,'100 mm',8,'Helvetica',align='right')
text(189,20,'请记录实际打印尺寸',9,align='right')
c.showPage()
c.save()
print(out.resolve())
