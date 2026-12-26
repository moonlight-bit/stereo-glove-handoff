"""Small stereo silhouette classifier for a fixed tabletop camera. Python 3.6+."""

import ctypes as ct
from pathlib import Path

import cv2
import numpy as np

cv2.setNumThreads(1)
K = np.ones((3, 3), np.uint8)


def bgr(buf):
    return cv2.cvtColor(buf.view(np.uint8).reshape(120, 320, 2), cv2.COLOR_BGR5652BGR)


def shape(eye):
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
    return np.concatenate([f, extra * np.array([12, 11, 1, 4, 12], np.float32)]), (
        2 * x,
        2 * y,
        2 * w,
        2 * h,
    )


def features(frame, mask=None):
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
        binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, K)
        halves.append(cv2.morphologyEx(binary, cv2.MORPH_CLOSE, K))
    return [shape(h) for h in halves], np.hstack(halves)


class Segment:
    def __init__(self, lib):
        library = ct.CDLL(str(lib))
        self.distance = library.distances
        self.distance.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_void_p, ct.c_int]
        self.distance.restype = None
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


class Model:
    def __init__(self, file, native=False):
        with np.load(str(file)) as d:
            self.examples = np.ascontiguousarray(d["examples"], dtype=np.float32)
            self.radius = d["radius"]
            self.bhn = bool(d["bhn"])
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
        return self.classify([shape(binary[:, :80]), shape(binary[:, 80:])], binary)

    def describe(self, frame, mask=None):
        items, binary = features(frame, mask if self.bhn else None)
        return self.classify(items, binary)

    def classify(self, items, binary):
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
