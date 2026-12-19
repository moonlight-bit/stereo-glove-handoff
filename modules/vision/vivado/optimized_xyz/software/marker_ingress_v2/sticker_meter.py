"""Detect 8 mm stickers and triangulate them in camera 1 coordinates."""
import cv2
import numpy as np


def centers(eye, saturation, previous=None, scale=1):
    if previous is None:
        full = cv2.cvtColor(eye, cv2.COLOR_RGB2HSV)
    result = []
    for i, (low, high) in enumerate([(0, 12), (31, 79), (98, 134)]):
        ox = oy = 0
        if previous is None:
            hsv = full
        else:
            cx, cy = map(int, previous[i])
            ox, oy = max(0, cx-36), max(0, cy-36)
            hsv = cv2.cvtColor(eye[oy:cy+37, ox:cx+37], cv2.COLOR_RGB2HSV)
        mask = cv2.inRange(hsv, (low, saturation, 38), (high, 255, 255))
        if low == 0:
            mask |= cv2.inRange(hsv, (168, saturation, 38), (179, 255, 255))
        mask = cv2.medianBlur(mask, 3)
        contours = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[-2]
        candidates = []
        for contour in contours:
            area = cv2.contourArea(contour)
            if not 35 <= area*scale*scale <= 2000:
                continue
            x, y, w, h = cv2.boundingRect(contour)
            if min(x,y) == 0 or x+w >= hsv.shape[1] or y+h >= hsv.shape[0]:
                continue
            if min(w,h) < 0.55*max(w,h) or area < 0.55*w*h:
                continue
            m = cv2.moments(contour)
            candidates.append((area, [ox+m['m10']/area, oy+m['m01']/area]))
        candidates.sort(reverse=True)
        if not candidates or (len(candidates) > 1 and candidates[0][0] < 2*candidates[1][0]):
            return None
        result.append(candidates[0][1])
    return np.array(result, dtype=np.float64)


def measure_markers(rgb, meter, previous=None):
    eyes = np.hsplit(rgb, 2)
    points = []
    for i, sat in enumerate((85, 105)):
        found = centers(eyes[i], sat, previous[i]) if previous else None
        if found is None:
            small = cv2.resize(eyes[i], (320, 360), interpolation=cv2.INTER_AREA)
            coarse = centers(small, sat, scale=2)
            if coarse is not None:
                found = centers(eyes[i], sat, coarse*2+0.5)
        if found is None:
            found = centers(eyes[i], sat)
        points.append(found)
    if previous is not None:
        previous.clear()
    if any(p is None for p in points):
        return None
    result = triangulate(points, meter)
    if result is not None:
        if previous is not None:
            previous.extend(points)
        draw_points(rgb, points)
    return result


def triangulate(points, meter, tolerance=2):
    a, b = [cv2.undistortPoints(p.reshape(-1,1,2), k, d, R=r, P=proj).reshape(-1,2)
            for p, (k,d,r,proj) in zip(points, meter.views)]
    if np.max(np.abs(a[:,1]-b[:,1])) > tolerance:
        return None
    cloud = cv2.triangulatePoints(meter.views[0][3], meter.views[1][3],
                                  a.T.copy(), b.T.copy())
    if np.any(np.abs(cloud[3]) < 1e-9):
        return None
    xyz = meter.views[0][2].T.dot(cloud[:3]/cloud[3]).T
    if not np.isfinite(xyz).all() or np.any(xyz[:,2] <= 0):
        return None
    distances = [round(float(np.linalg.norm(xyz[i]-xyz[j])),1)
                 for i,j in [(0,1),(0,2),(1,2)]]
    return dict(cm=(xyz/10).round(2).tolist(), mm=distances)


def draw_points(rgb, points):
    for side, rows in enumerate(points):
        for label, (x,y) in zip('RGB', rows):
            x, y = round(float(x))+(rgb.shape[1]//2)*side, round(float(y))
            cv2.circle(rgb, (x,y), 8, (255,210,60), 1)
            cv2.putText(rgb,label,(x-4,y-11),0,0.36,(255,210,60),1)


def configure_stickers(cfg):
    cfg.update(min_area=28, max_area=2000)
    # V2 selects the second 640 pixels with eye_left=1.
    # The first half ('R') sees the green sticker at lower saturation.
    # Keep dark glove texture out of the blue mask by gating brightness.
    for eye, green_sat in [('R', 55), ('L', 78)]:
        for name,lo,hi,s,v in [('red',168,12,126,42),('green',33,76,green_sat,70),
                               ('blue',98,132,118,78),('yellow',20,20,110,255)]:
            cfg[eye][name] = dict(h_min=lo,h_max=hi,s_min=s,v_min=v)
    return cfg


def hardware_points(hardware, token):
    eyes = []
    for eye in ('R', 'L'):
        regions, info = hardware.eye(token, eye)
        if info['errors']:
            return None
        selected = []
        for color in ('red', 'green', 'blue'):
            candidates = []
            for region in regions:
                if region['color'] != color:
                    continue
                x, y, w, h = region['bbox']
                if x <= 0 or y <= 0 or x+w >= 640 or y+h >= 720:
                    continue
                if min(w,h) >= 0.55*max(w,h) and region['area_px'] >= 0.55*w*h:
                    candidates.append(region)
            candidates.sort(key=lambda p: p['area_px'], reverse=True)
            if not candidates or (len(candidates)>1 and
                                  candidates[0]['area_px'] < 2*candidates[1]['area_px']):
                return None
            selected.append([candidates[0]['u'], candidates[0]['v']])
        eyes.append(np.array(selected, dtype=np.float64))
    return eyes

