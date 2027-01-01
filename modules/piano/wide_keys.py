"""Contact experiment for a C-based extended keyboard centred on the existing A4 ruler."""
import ctypes as ct
import math

from four_lesson import Trial, IDS, HOME
from key_layout import NOTES, WHITE
from piano import lib, D, I
from wide_range import PITCH, SEAMS, key_count

lib.contact_wide.argtypes = list(lib.contact_four12.argtypes)+[I]
lib.contact_wide.restype = I


def label(code,base=3):
    return NOTES[code%12][:-1]+str(base+code//12)


class WideTrial(Trial):
    """Calibrate on the paper C/D/G/A, then test a wider *independent* surface."""
    @classmethod
    def for_mat(cls,sheet):
        """Use a seven-white (C4..B4) or fourteen-white (C3..B4) ruler."""
        plane = sheet['plane']
        # Calibration stores one seventh of the distance between A and B.
        span = 2 if plane['key_mm']>=32 else 1
        w,h = plane['key_mm']/span,plane['depth_mm']
        if sheet.get('size_source')!='ruler' or not 16<=w<=26 or not 85<=h<=160:
            raise ValueError('Use --paper with the measured 7 or 14 white-key width and depth in mm')
        trial = cls(sheet,pitch=w)
        trial.surface = 'mat'
        trial.x0,trial.y0 = -7*w*(2-span),0.
        trial.contact[1] = h
        trial.contact[6] = 43.*h/112.
        trial.contact[7] = 5.*w/PITCH
        return trial

    def at_home(self,name,pad):
        if self.surface!='mat':
            return super().at_home(name,pad)
        x,y,z = pad
        centre = self.x0+(7.5+WHITE.index(HOME[name]))*self.pitch
        return abs(x-centre)<.43*self.pitch and 7<y<self.contact[6]-2 and 1<z<19

    def __init__(self,sheet,whites=15,pitch=PITCH,offset_mm=0.):
        super().__init__(sheet)
        if (type(whites)!=int or not 7<=whites<=38 or not 16<=pitch<=26 or
                not math.isfinite(offset_mm) or abs(offset_mm)>60):
            raise ValueError('Expected 7..38 white keys, 16..26 mm pitch and centre offset within 60 mm')
        self.whites,self.pitch = whites,pitch
        self.surface = 'a4-proxy'
        self.width = whites*pitch
        self.x0 = 3.5*self.plane['key_mm']+offset_mm-self.width/2
        self.y0 = .5*self.plane['depth_mm']-56.
        self.contact = (D*13)(pitch,112.,2.,3.5,7.,.08,43.,5.,*(i*pitch for i in SEAMS))
        self.white_names = tuple(label((i//7)*12+i%7) for i in range(whites))
        self.edge = dict(zip(IDS,(0,1,whites-2,whites-1)))
        self.program = tuple({k:self.white_names[self.edge[k]] for k in g}
                             for g in [('L3',),('L2',),('R2',),('R3',),('L3','R3'),('L2','R2'),IDS])

    def sense(self,name,stamp,point,skipped):
        if point is not None:
            point[0] -= self.x0
            point[1] -= self.y0
        key = I()
        op = lib.contact_wide(self.states[name],stamp*1e-6,point,self.contact,
                              ct.byref(key),skipped,self.whites)
        if op<0:
            raise RuntimeError('Bad wide keyboard configuration')
        return op,label(key.value) if op else None

    def info(self):
        return dict(whites=self.whites,notes=key_count(self.whites),pitch=self.pitch,
                    surface=self.surface,depth_mm=self.contact[1],
                    origin=[self.x0,self.y0],white_notes=self.white_names,
                    target_x_mm={k:self.x0+(i+.5)*self.pitch for k,i in self.edge.items()})
