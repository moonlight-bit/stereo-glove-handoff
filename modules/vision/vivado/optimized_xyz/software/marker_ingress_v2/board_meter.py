"""Stereo depth in the first camera's optical frame, in millimetres."""
import cv2
import numpy as np


class BoardMeter:
    def __init__(self, path):
        with np.load(str(path)) as data:
            self.views = [(data['K'+i], data['D'+i], data['R'+i], data['P'+i])
                          for i in ('1', '2')]
            self.pitch = float(data['square_mm'])

    def measure(self, rgb):
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        points = []
        for eye in np.hsplit(gray, 2):
            small = cv2.resize(eye, (320, 360), interpolation=cv2.INTER_AREA)
            ok, corners = cv2.findChessboardCorners(small, (9, 6))
            if not ok:
                return None
            corners = corners.reshape(-1, 1, 2) * 2 + 0.5
            cv2.cornerSubPix(eye, corners, (5, 5), (-1, -1),
                             (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 25, 0.01))
            points.append(corners)
        left, right = points
        if np.dot((left[-1]-left[0]).ravel(), (right[-1]-right[0]).ravel()) < 0:
            points[1] = right[::-1].copy()
        rect = [cv2.undistortPoints(p.astype(np.float64), k, d, R=r, P=proj).reshape(-1, 2)
                for p, (k, d, r, proj) in zip(points, self.views)]
        dy = np.abs(rect[0][:, 1] - rect[1][:, 1])
        if not np.isfinite(dy).all() or np.percentile(dy, 95) > 2:
            return None
        cloud = cv2.triangulatePoints(self.views[0][3], self.views[1][3],
                                      rect[0].T.copy(), rect[1].T.copy())
        if np.any(np.abs(cloud[3]) < 1e-9):
            return None
        xyz = self.views[0][2].T.dot(cloud[:3] / cloud[3]).T
        if not np.isfinite(xyz).all() or np.min(xyz[:, 2]) <= 0:
            return None
        grid = xyz.reshape(6, 9, 3)
        for axis in (0, 1):
            steps = np.linalg.norm(np.diff(grid, axis=axis), axis=2)
            if abs(np.median(steps) - self.pitch) > self.pitch * 0.15:
                return None
        center = np.median((xyz + xyz[::-1]) / 2, axis=0)
        for i, p in enumerate(points):
            offset = np.array([640*i, 0])
            for corner in p.reshape(-1, 2):
                cv2.circle(rgb, tuple((corner + offset).astype(int)), 3, (52, 255, 139), -1)
            mid = (p[22, 0] + p[31, 0]) / 2 + offset
            cv2.circle(rgb, tuple(mid.astype(int)), 9, (255, 180, 25), 3)
        return [round(float(x)/10, 2) for x in center]
