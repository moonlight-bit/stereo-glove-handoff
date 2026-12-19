"""Causal smoothing of measured VGA joint directions. Python 3.6, no NumPy."""
import math


def _unit(x, y, z):
    norm2 = x*x+y*y+z*z
    if not 1e-12 < norm2 < math.inf:
        raise ValueError('Invalid segment')
    scale = 1./math.sqrt(norm2)
    return x*scale, y*scale, z*scale


def _links(pts):
    (x, y, z), (a, b, c), (u, v, w) = pts
    if not (z > 0 and c > 0 and w > 0):
        raise ValueError('Invalid camera depth')
    return _unit(a-x, b-y, c-z), _unit(u-a, v-b, w-c)


def _angle(first, second):
    x, y, z = first
    u, v, w = second
    a, b, c = y*w-z*v, z*u-x*w, x*v-y*u
    return math.degrees(math.atan2(math.sqrt(a*a+b*b+c*c), x*u+y*v+z*w))


def _blend(old, new, alpha):
    return (old[0]+alpha*(new[0]-old[0]), old[1]+alpha*(new[1]-old[1]),
            old[2]+alpha*(new[2]-old[2]))


class AngleFilter:
    """One instance per camera stream. No output for a missing observation.

    The two directions share a filter gain. Comparing their signed difference
    before taking the unsigned angle suppresses jitter around straight fingers.
    A sustained bend raises the gain. Timing comes from the PL, not UDP arrival.
    """

    def __init__(self):
        self._state = {}
        self._last = None
        self._mode = None

    def update(self, doc):
        stamp = doc.get('capture_boundary_timestamp_us')
        mode = doc.get('mode')
        if type(stamp) is not int or not 0 <= stamp < 1 << 64:
            self._state.clear()
            self._last = None
            return {}
        if self._last is None or stamp <= self._last or mode != self._mode:
            self._state.clear()
        self._last, self._mode = stamp, mode
        degrees, points = doc.get('degrees'), doc.get('xyz_mm')
        if (doc.get('status') not in (None, 'ok', 'both', 'partial')
                or not isinstance(degrees, dict) or not isinstance(points, dict)):
            return {}
        out = {}
        for name, angle in degrees.items():
            if (name not in ('index', 'middle') or mode not in (None, name, 'dual')
                    or type(angle) not in (int, float) or not 0. <= angle <= 180.):
                continue
            try:
                first, second = _links(points[name])
                out[name] = self._filter(name, stamp, first, second)
            except (TypeError, ValueError, KeyError, OverflowError):
                self._state.pop(name, None)
        return out

    def _filter(self, name, stamp, first, second):
        previous = self._state.get(name)
        motion = (0., 0., 0.)
        if previous and 0 < stamp-previous[0] < 100000:
            last, a, b, moving = previous
            dt = (stamp-last)*1e-6
            # Smooth a signed innovation. An isolated depth error or a rigid
            # rotation should not immediately switch off the low-pass filter.
            delta = (first[0]-a[0]-second[0]+b[0],
                     first[1]-a[1]-second[1]+b[1],
                     first[2]-a[2]-second[2]+b[2])
            # A gap adds no new evidence. Cap the motion estimate at one
            # nominal frame and the direction update at two nominal frames.
            motion = _blend(moving, delta, 1.-math.exp(-min(dt, .016)/.035))
            x, y, z = motion
            activity = min(1., max(0., (x*x+y*y+z*z-.03)/.15))
            # Time constant ranges from 50 ms at rest to about 8.3 ms.
            alpha = 1.-math.exp(-min(dt, .032)*(1.+5.*activity)/.050)
            first = _unit(*_blend(a, first, alpha))
            second = _unit(*_blend(b, second, alpha))
        self._state[name] = (stamp, first, second, motion)
        return _angle(first, second)
