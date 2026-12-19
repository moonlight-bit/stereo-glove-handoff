"""Left camera coordinates, mm. Axes along red->green and towards blue."""
from math import sqrt, isfinite


def cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


def unit(a):
    length = sqrt(sum(x*x for x in a))
    return [x/length for x in a] if length > 1e-6 else None


def solve(result):
    # Loose gates for this specific sticker plate (59, 74, 75 mm).
    if any(abs(d-ref) > .18*ref for d, ref in zip(result['mm'], (59, 74, 75))):
        return None
    p = result['cm']
    if not all(isfinite(x) for row in p for x in row):
        return None
    cols = list(zip(*p))
    x = unit([g-r for r,g,b in cols])
    z = x and unit(cross(x, [b-r for r,g,b in cols]))
    if not z:
        return None
    return [[sum(col)*10/3 for col in cols], list(zip(x, cross(z,x), z))]
