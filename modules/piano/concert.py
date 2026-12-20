"""Projection shared by the offline instrument and the board. Input in key units."""
from key_layout import aim, PITCH, DEPTH, BLACK, BLACK_CENTERS, BLACK_FRONT, BLACK_WIDTH

REAR, FRONT = 126., 557.
FAR_PITCH, NEAR_PITCH = 136., 165.
LIFT = 25.


def project(u,v):
    # Intersect a pinhole view with the keytops, with v=0 at the front edge.
    s = NEAR_PITCH*v/(FAR_PITCH+(NEAR_PITCH-FAR_PITCH)*v)
    x = 640+(u-3.5)*(NEAR_PITCH+(FAR_PITCH-NEAR_PITCH)*s)
    return round(x),round(FRONT+(REAR-FRONT)*s)


def target(note):
    x,y = aim(note)
    u,v = project(x/PITCH,y/DEPTH)
    return u,v-int(LIFT if note in BLACK else 0)


def fingertip(u,v,z):
    """Blend the *visual* raised black key offset over the edge guard band.

    The physical paper plane is flat. This transform never changes contact height.
    """
    x,y=project(max(-.5,min(7.5,u)),max(0.,min(1.,v)))
    rise=0.
    if v*DEPTH>BLACK_FRONT-2.:
        dx=min(abs(u*PITCH-c) for c in BLACK_CENTERS)
        edge=min(BLACK_WIDTH*.5-dx,v*DEPTH-BLACK_FRONT)
        rise=LIFT*max(0.,min(1.,.5+.25*edge))
    return x,max(151,y-round(rise+1.55*max(0.,min(50.,z))))
