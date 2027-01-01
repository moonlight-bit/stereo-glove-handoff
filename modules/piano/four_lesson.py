"""Two-glove verification exercise. Never changes the two-finger calibration."""
import ctypes as ct
from collections import deque

import numpy as np

from four_track import IDS
from key_layout import aim, black_geometry, NOTES, PITCH
from repertoire import steps
from piano import lib, D, I
lib.contact_four12.argtypes = lib.contact_orange12.argtypes

HOME = dict(zip(IDS, ('C4', 'D4', 'G4', 'A4')))
STEPS = tuple((name,) for name in IDS)*2 + (('L2','R2'), ('L3','R3'), IDS)


class Trial:
    def __init__(self, sheet, score=None):
        self.plane = sheet['plane']
        if score is None:
            self.program = tuple({k:HOME[k] for k in group} for group in STEPS)
        else:
            self.program = tuple({k:note for note,k in group['keys']}
                                 for group in steps(score,two_hands=True))
        self.phase = 'touch'
        self.level = {}
        self.samples = deque(maxlen=20)
        self.pos = 0
        self.attempts = []
        self.held = {}
        self.together = {}
        self.states = {}
        self.last = None
        self.events = []
        self.feedback = ''
        self.lift_start = None

    @property
    def target(self):
        if self.phase == 'touch':
            return IDS
        return tuple(self.program[self.pos]) if self.phase == 'play' else ()

    def paper_moved(self):
        # Cancel an in-flight chord. Its strokes must not count across poses.
        self.held.clear()
        self.together.clear()
        self.samples.clear()
        self.lift_start = self.last = None
        for state in self.states.values():
            lib.init_contact(state)
        if self.states:
            self.phase, self.feedback = 'release', 'paper'

    def at_home(self, name, pad):
        x, y, z = pad
        return (abs(x/self.plane['key_mm'] - aim(HOME[name])[0]/PITCH) < .43
                and 7 < y < 46 and 1 < z < 19)

    def raised(self, name, pad):
        return pad[2]-self.level[name] >= (10 if self.phase == 'lift' else 7)

    def setup(self, stamp, hits):
        if self.phase == 'touch':
            if self.samples and stamp-self.samples[0][0] > 800000:
                self.samples.clear()
            if any(not self.at_home(k,hits[k]['pad']) for k in hits):
                self.samples.clear()
                return
            if len(hits) != 4:
                return
            self.samples.append((stamp,[hits[k]['pad'][2] for k in IDS]))
            if len(self.samples) < 20:
                return
            z = np.asarray([p for t,p in self.samples])
            if np.max(np.ptp(z,axis=0)) > 6:
                return
            self.level = dict(zip(IDS, np.median(z, axis=0).tolist()))
            self.samples.clear()
            self.phase = 'lift'
            return
        if not all(k in hits and self.raised(k, hits[k]['pad']) for k in IDS):
            self.lift_start = None
            return
        if self.lift_start is None:
            self.lift_start = stamp
        if stamp-self.lift_start < (300000 if self.phase=='lift' else 65000):
            return
        if self.phase == 'lift':
            w, d = self.plane['key_mm'], self.plane['depth_mm']
            self.cfg = (D*13)(w,d,2.,3.5,7.,.08,*black_geometry(w,d))
            for k in IDS:
                self.states[k] = ct.create_string_buffer(lib.contact_bytes())
                lib.init_contact(self.states[k])
        self.together.clear()
        self.phase = 'done' if self.pos == len(self.program) else 'play'
        self.feedback = ''
        self.lift_start = None

    def sense(self, name, stamp, point, skipped):
        key = I()
        op = lib.contact_four12(self.states[name], stamp*1e-6, point, self.cfg,
                                ct.byref(key), skipped)
        return op, NOTES[key.value] if op else None

    def marker(self, name, stamp, pad, skipped):
        point = None if pad is None else (D*3)(pad[0], pad[1], pad[2]-self.level[name])
        op,note = self.sense(name, stamp, point, skipped)
        if not op:
            return
        self.events.append((stamp,name,('','on','off','lost')[op],note))
        if op == 1:
            self.held[name] = note
            if self.phase == 'play':
                self.together[name] = stamp
        else:
            self.held.pop(name,None)

    def step(self, seq, stamp, hits):
        if self.phase == 'done':
            return
        delta = 1 if self.last is None else (seq-self.last[0]) & 0xffffffff
        dt = 0 if self.last is None else stamp-self.last[1]
        if not 0 < delta < 2**31 or (self.last and dt <= 0):
            return
        self.last = seq,stamp
        hole = delta != 1 or dt > 50000
        if dt > 100000:
            self.samples.clear()
        if hole and (dt > 50000 or delta > 2):
            self.lift_start = None
        if self.phase in ('touch','lift'):
            self.setup(stamp,hits)
            if self.phase != 'play':
                return
        short = delta == 2 and 26000 <= dt <= 36000
        for k in IDS:
            if hole and not short:
                self.marker(k,stamp,None,False)
            self.marker(k,stamp,hits[k]['pad'] if k in hits else None,short)
        if self.phase == 'release':
            if not self.held:
                self.setup(stamp,hits)
            return
        if not self.together:
            return
        wanted = self.target
        spread = stamp-min(self.together.values())
        if any(k not in self.held or k not in hits for k in self.together):
            status = 'retry'
        elif any(k not in wanted or self.held[k]!=self.program[self.pos][k] for k in self.together):
            status = 'wrong'
        elif spread > 95000:
            status = 'late'
        elif len(self.together) < len(wanted):
            return
        else:
            status = 'ok'
        self.attempts.append(dict(stamp=stamp, step=self.pos+1, target=wanted, expected=self.program[self.pos],
                                  actual=self.held.copy(), status=status, spread_us=spread))
        self.pos += int(status == 'ok')
        self.feedback = status
        self.phase = 'release'
        self.together.clear()
        self.lift_start = None
