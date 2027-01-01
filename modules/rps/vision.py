"""Small stereo silhouette classifier for a fixed tabletop camera. Python 3.6+."""

import ctypes as ct
from pathlib import Path

import cv2
import numpy as np

cv2.setNumThreads(1)
K = np.ones((3, 3), np.uint8)


def bgr(buf):
    return cv2.cvtColor(buf.view(np.uint8).reshape(120, 320, 2), cv2.COLOR_BGR5652BGR)


def shape(eye, version=1):
    contours = cv2.findContours(eye.copy(), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[
        -2
    ]
    if not contours:
        return None
    c = max(contours, key=cv2.contourArea)
    area = cv2.contourArea(c)
    x, y, w, h = cv2.boundingRect(c)
    if (
        area < 215
        or area > 3200
        or w < 16
        or h < 13
        or y + h < 17
        or y > eye.shape[0] - 18
    ):
        return None
    # Keep finger gaps and holes, omit disconnected colour fragments.
    roi = np.zeros((h, w), np.uint8)
    cv2.drawContours(roi, [c], -1, 255, -1, offset=(-x, -y))
    roi = cv2.bitwise_and(roi, eye[y : y + h, x : x + w])
    f = (
        cv2.resize(roi, (20, 16), interpolation=cv2.INTER_AREA)
        .reshape(-1)
        .astype(np.float32)
        / 255.0
    )
    hull = max(1, cv2.contourArea(cv2.convexHull(c)))
    extra = np.array(
        [area / hull, area / w / h, h / 60.0, w / 80.0, w / (w + h)], np.float32
    )
    weights = [12, 11, 1, 4, 12]
    if version == 2:
        # Folded fingers frequently leave a hole below the V. Also retain
        # absolute span, lost when the silhouette is normalised to 20 x 16.
        extra[2] = max(0.0, 1.0 - cv2.countNonZero(roi) / area)
        weights = [10, 10, 18, 21, 12]
    return np.concatenate([f, extra * np.array(weights, np.float32)]), (
        2 * x,
        2 * y,
        2 * w,
        2 * h,
    )


def clean(binary):
    return cv2.morphologyEx(
        cv2.morphologyEx(binary, cv2.MORPH_OPEN, K), cv2.MORPH_CLOSE, K
    )


def features(frame, mask=None, version=1):
    halves = []
    for side in (0, 1):
        x = 160 * side
        small = cv2.resize(
            frame[:, x : x + 160], (80, 60), interpolation=cv2.INTER_AREA
        )
        ycc = cv2.cvtColor(
            cv2.blur(small, (3, 3), borderType=cv2.BORDER_REPLICATE),
            cv2.COLOR_BGR2YCrCb,
        )
        binary = cv2.inRange(ycc, (40, 133, 75), (254, 168, 131))
        binary[48:][ycc[48:, :, 1] < 136] = 0
        if mask is not None:
            support = mask[:, x // 2 : x // 2 + 80]
            binary[support > 0] = 255
        halves.append(clean(binary))
    return [shape(h, version) for h in halves], np.hstack(halves)


class Segment:
    def __init__(self, lib):
        library = ct.CDLL(str(lib))
        self.distance = library.distances
        self.distance.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_void_p, ct.c_int]
        self.distance.restype = None
        self.finish = library.finish_mask
        self.finish.argtypes = [ct.c_void_p] * 2
        self.finish.restype = None
        self.fn = library.segment_half
        self.fn.argtypes = [ct.c_void_p] * 3
        self.fn.restype = None
        self.out = np.empty((60, 160), np.uint8)
        self.tmp = np.empty_like(self.out)

    def match(self, item, templates):
        if (
            item.shape != (325,)
            or item.dtype != np.float32
            or not item.flags.c_contiguous
        ):
            raise ValueError("expected 325 float32 features")
        out = np.empty(templates.shape[:2], np.float32)
        self.distance(
            item.ctypes.data, templates.ctypes.data, out.ctypes.data, out.size
        )
        return np.min(out, axis=1)

    def __call__(self, buf):
        if (
            buf.shape != (120, 320)
            or buf.dtype != np.uint16
            or not buf.flags.c_contiguous
        ):
            raise ValueError("expected packed 120x320 native RGB565")
        self.fn(buf.ctypes.data, self.out.ctypes.data, self.tmp.ctypes.data)
        return self.out


SPREAD_WEIGHT = np.asarray([1.0, 1.52, 0.77], dtype=np.float32)


V_WEIGHT = np.asarray([1.0, 0.78, 1.16], dtype=np.float32)


def shape_hint(dist, area, threshold, solidity, boundary):
    """A dense silhouette near the camera is weak evidence of spread.
    Preserve an unambiguous template decision in either direction.
    """
    rock, scissors, paper = dist
    return (
        boundary is not None
        and solidity >= boundary
        and 0.80 * threshold <= area < 1.15 * threshold
        and scissors < rock * 0.85
        and scissors <= 1.10 * paper
    )


def spread_cue(dist, boxes, area, threshold, radius, span):
    rock, scissors, paper = dist
    return bool(
        0.80 * threshold <= area <= 1.55 * threshold
        and all(b and b[2] >= 0.40 * span for b in boxes)
        and (
            sum(b[2] for b in boxes) >= span
            or (
                area >= 1.15 * threshold
                and sum(b[2] for b in boxes) >= 0.95 * span
                and all(b[3] >= 100 for b in boxes)
                and any(b[0] + b[2] >= 158 for b in boxes)
            )
        )
        and (area >= threshold or (paper <= 1.15 * scissors and 1.25 * paper < rock))
        and min(scissors, paper) < rock
        and paper < 1.22 * radius[2]
        and paper <= 1.65 * scissors
        and scissors < 1.5 * paper
    )


class Model:
    def __init__(self, file, native=False):
        with np.load(str(file)) as d:
            self.examples = np.ascontiguousarray(d["examples"], dtype=np.float32)
            self.radius = d["radius"]
            self.spread = float(d["spread"]) if "spread" in d.files else None
            self.detail = None
            self.bhn = bool(d["bhn"])
            self.version = int(d["version"]) if "version" in d.files else 1
            if self.version not in (1, 2):
                raise ValueError("unknown feature version")
        self.span = self.solidity_boundary = None
        if self.spread and self.version == 2:
            # Unrotated exemplars from the current session come first. Each
            # stores width as 21*w/80, boxes report twice that pixel size.
            # The first geometry feature is 10 * (contour area / hull area).
            # Only learn a boundary if this user's classes separate.
            solid = (
                np.median(self.examples[:, 1:, :15:5, -5].mean(axis=0), axis=1) * 0.1
            )
            if solid[0] - solid[1] >= 0.06:
                self.solidity_boundary = float(solid.mean())
            widths = self.examples[:, :, :15:5, -2].sum(axis=0) * (160.0 / 21)
            self.span = float(
                max(1.18 * np.median(widths[1]), 0.93 * np.median(widths[2]))
            )
        if native and (
            self.examples.ndim != 4
            or self.examples.shape[:2] != (2, 3)
            or self.examples.shape[-1] != 325
            or self.examples.shape[2] == 0
        ):
            raise ValueError("expected stereo 3-class model with 325 features")
        self.native = (
            Segment(Path(__file__).resolve().with_name("extract.so"))
            if native and not self.bhn
            else None
        )

    def detect(self, buf, mask=None):
        if not self.native:
            return self.describe(bgr(buf), mask)
        binary = self.native(buf)
        return self.classify(
            [shape(binary[:, :80], self.version), shape(binary[:, 80:], self.version)],
            binary,
        )

    def from_pl(self, mask):
        """RPS1 masks are raw threshold bits. They replace software colour filtering."""
        if self.bhn or mask.shape != (60, 160) or mask.dtype != np.bool_:
            raise ValueError("expected RPS1 boolean stereo mask")
        raw = mask.astype(np.uint8) * 255
        if self.native:
            self.native.finish(raw.ctypes.data, self.native.tmp.ctypes.data)
            binary = raw
        else:
            binary = np.hstack([clean(raw[:, :80]), clean(raw[:, 80:])])
        return self.classify(
            [shape(binary[:, :80], self.version), shape(binary[:, 80:], self.version)],
            binary,
        )

    def describe(self, frame, mask=None):
        items, binary = features(frame, mask if self.bhn else None, self.version)
        return self.classify(items, binary)

    def classify(self, items, binary):
        self.detail = None
        scores = []
        boxes = []
        for side, item in enumerate(items):
            boxes.append(None if not item else item[1])
            if item is None:
                continue
            if self.native:
                nearest = self.native.match(item[0], self.examples[side])
            else:
                dist = self.examples[side] - item[0]
                nearest = np.min(np.sum(dist * dist, axis=2), axis=1)
            scores.append(nearest)
        if not scores:
            return -1, 0.0, boxes, binary
        distance = sum(scores) / len(scores)
        if self.span and len(scores) == 2:
            # Only break a close V/open-hand contest. Preserve the rock
            # distance, reject distant shapes and large one-sided clutter.
            area = cv2.countNonZero(binary)
            revised = spread_cue(
                distance, boxes, area, self.spread, self.radius, self.span
            )
            hint = int(revised)
            if revised:
                solidity = 0.05 * (float(items[0][0][-5]) + float(items[1][0][-5]))
                if shape_hint(
                    distance, area, self.spread, solidity, self.solidity_boundary
                ):
                    hint = 2
                weight = V_WEIGHT if hint == 2 else SPREAD_WEIGHT
                scores = [q * weight for q in scores]
                distance = sum(scores) / len(scores)
            self.detail = (hint, distance)
        label = int(np.argmin(distance))
        best, second = sorted(distance)[:2]
        gap = (second - best) / (second + 1e-6)
        similarity = max(0.0, 1 - best / (self.radius[label] + 1e-5))
        # Similarity is a decision margin, not a probability.
        conf = min(1.0, float(0.36 + gap * 0.70 + similarity * 0.24))
        if (
            best >= self.radius[label]
            or gap < 0.065
            or len(scores) == 1
            and gap < 0.125
        ):
            return -1, 0.0, boxes, binary
        if any(q[label] > np.min(q) * 1.55 + 6 for q in scores):
            return -1, 0.0, boxes, binary
        return label, conf, boxes, binary


def evidence(boxes, binary):
    """Presence is intentionally independent of the classifier's rejection."""
    area = cv2.countNonZero(binary)
    present = any(boxes) or area >= 730
    # Require a plausible region in both views before locking. At least
    # one view must show the hand close to the middle of the frame.
    inside = any(
        30 <= x + w / 2 <= 130 and 17 <= y + h / 2 <= 103 and w >= 38
        for x, y, w, h in (b for b in boxes if b is not None)
    )
    return present, bool(inside and all(boxes) and area >= 720), area


class MaskComparator:
    """Only for same-frame equivalence checks. No image or mask is stored."""

    def __init__(self, library=None):
        lib = ct.CDLL(str(library or Path(__file__).resolve().with_name("extract.so")))
        self.fn = lib.reference_mask
        self.fn.argtypes = [ct.c_void_p, ct.c_void_p]
        self.fn.restype = None
        self.out = np.empty((60, 160), np.uint8)

    def verify(self, pixels, mask):
        if (
            pixels.dtype != np.uint16
            or pixels.shape != (120, 320)
            or not pixels.flags.c_contiguous
            or mask.shape != (60, 160)
            or mask.dtype != np.bool_
        ):
            raise ValueError("bad RPS1 comparison buffers")
        self.fn(pixels.ctypes.data, self.out.ctypes.data)
        difference = np.count_nonzero((self.out != 0) != mask)
        if difference:
            raise RuntimeError(f"Raw PL mask differs at {difference} cells")
