"""Shared paper, display and contact geometry. Origin is A, at the near left in mm."""
WHITE = ('C4', 'D4', 'E4', 'F4', 'G4', 'A4', 'B4')
BLACK = ('C#4', 'D#4', 'F#4', 'G#4', 'A#4')
WIDTH, DEPTH = 168., 120.
PITCH = WIDTH / len(WHITE)
# Offset the outer accidentals slightly so the exposed white tails are more even.
BLACK_CENTERS = (23., 49., 95., 120., 145.)
BLACK_WIDTH = 13.5
BLACK_FRONT = 48.
WHITE_STRIKE = 30.
TARGETS = ((0, 0), (WIDTH, 0), (WIDTH, DEPTH), (0, DEPTH), (24, 70), (144, 60))
NOTES = WHITE + BLACK  # Keep white indices 0..6 for the C++ contact latch.
BLACK_STRIKE = 83.


def aim(note):
    """Suggested contact point in the same mm frame as the printed guide."""
    if note in WHITE:
        return (WHITE.index(note)+.5)*PITCH, WHITE_STRIKE
    return BLACK_CENTERS[BLACK.index(note)], BLACK_STRIKE


def tail_center(i):
    """Centre text in the exposed part of a white key, between its neighbours."""
    x = (i+.5)*PITCH
    half = BLACK_WIDTH/2
    left = max([i*PITCH] + [v+half for v in BLACK_CENTERS if v<x])
    right = min([(i+1)*PITCH] + [v-half for v in BLACK_CENTERS if v>x])
    return (left+right)/2


def black_geometry(key_mm, depth_mm):
    """Append these measured dimensions to the contact configuration for core.cpp."""
    scale = key_mm/PITCH
    return [BLACK_FRONT*depth_mm/DEPTH, BLACK_WIDTH*scale/2] + [x*scale for x in BLACK_CENTERS]
