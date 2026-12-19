"""PC-side calibration of the VGA60 RGB565 capture, in DDR order R then L."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np


SIZE = (640, 480)
GRID = (9, 6)
PITCH = 25.0
TARGET = np.zeros((GRID[0] * GRID[1], 3), np.float32)
TARGET[:, :2] = np.mgrid[:GRID[0], :GRID[1]].T.reshape(-1, 2) * PITCH
MIN_PAIRS = 20
MIN_TRAIN = 16


def detect(gray_or_bgr, fast=False):
    """Return 54 subpixel corners [N,1,2] or None. Never rescale a wrong mode."""
    image = np.asarray(gray_or_bgr)
    if image.shape[:2] != SIZE[::-1] or image.dtype != np.uint8:
        raise ValueError("expected a 640x480 uint8 VGA60 eye")
    if image.ndim == 3 and image.shape[2] == 3:
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    elif image.ndim != 2:
        raise ValueError("expected grayscale or BGR")
    image = np.ascontiguousarray(image)
    # Short sensor exposure at profile 5 can leave even the white squares
    # below level 40. Ignore isolated hot pixels when stretching contrast.
    hist = cv2.calcHist([image], [0], None, [256], [0, 256]).ravel().cumsum()
    low, high = np.searchsorted(hist, [0.01 * image.size, 0.99 * image.size])
    dark = high < 115 or high - low < 70
    if dark and high - low >= 8:
        lut = np.clip((np.arange(256) - low) * (255.0 / (high - low)), 0, 255)
        image = cv2.LUT(image, lut.astype(np.uint8))
    # In the dimmer eye, pixel-level colour noise can move cornerSubPix by
    # several pixels. Use the sector-based estimator for all offline views.
    if not fast:
        found, sb = cv2.findChessboardCornersSB(image, GRID, flags=cv2.CALIB_CB_NORMALIZE_IMAGE)
        if found:
            return sb
    flags = cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_NORMALIZE_IMAGE
    ok, pts = cv2.findChessboardCorners(image, GRID, flags | cv2.CALIB_CB_FAST_CHECK)
    if ok:
        cv2.cornerSubPix(image, pts, (5, 5), (-1, -1),
                         (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, .01))
    elif fast and dark:
        ok, pts = cv2.findChessboardCornersSB(image, GRID, flags=cv2.CALIB_CB_NORMALIZE_IMAGE)
    return pts if ok else None


def _aligned(a, b):
    # The unmarked rectangular board can be returned in opposite 180° orders.
    a, b = [np.ascontiguousarray(p, np.float32).reshape(-1, 1, 2) for p in (a, b)]
    if (a[-1] - a[0]).ravel() @ (b[-1] - b[0]).ravel() < 0:
        b = b[::-1].copy()
    return a, b


def check_pair(first_corners, second_corners, previous=()):
    """Return ('', descriptor) if usable, or (reason, None). previous contains descriptors."""
    for eye, points in zip(('R', 'L'), (first_corners, second_corners)):
        if points is None or np.shape(points) not in ((54, 1, 2), (54, 2)):
            return 'missing_' + eye, None
        if not np.isfinite(points).all():
            return 'invalid_' + eye, None
    a, b = _aligned(first_corners, second_corners)
    for eye, p in zip(('R', 'L'), (a, b)):
        if np.any(p < 6) or np.any(p >= np.array(SIZE) - 6):
            return 'border_' + eye, None
        grid = p.reshape(6, 9, 2)
        for axis in (0, 1):
            steps = np.linalg.norm(np.diff(grid, axis=axis), axis=2)
            if steps.min() < 8:
                return 'small_' + eye, None
        hull = cv2.convexHull(p)
        if cv2.contourArea(hull) < .035 * np.prod(SIZE):
            return 'small_' + eye, None
    if np.percentile(np.abs(a[:, 0, 1] - b[:, 0, 1]), 95) > 60:
        return 'eye_mismatch', None
    # Distances in pixels between corresponding four extreme corners. Keep changes
    # in position, scale, roll and tilt. Reverse both grids for a possible half-turn.
    desc = np.stack([p[[0, 8, 45, 53], 0, :] for p in (a, b)])
    if len(previous):
        diff = np.asarray(previous) - np.array([desc, desc[:, ::-1]])[:, None]
        if np.sqrt((diff ** 2).sum(axis=-1).mean(axis=(-1, -2))).min() < 15:
            return 'similar', None
    return '', desc


def _record(folder):
    path = folder / 'capture.json'
    if not path.is_file():
        return None
    doc = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(doc, dict) or doc.get('profile') != 5:
        raise ValueError(f'{path} expected VGA60 profile 5')
    if any(type(doc.get(k)) is not int or not 0 <= doc[k] < 2**bits
           for k, bits in (('frame_id', 32), ('timestamp_us', 64))):
        raise ValueError(f'{path} invalid frame counters')
    if 'descriptor' in doc:
        desc = np.asarray(doc['descriptor'], float)
        if desc.shape != (2, 4, 2) or not np.isfinite(desc).all():
            raise ValueError(f'{path} invalid corner descriptor')
    return doc


def collect(root, report=None):
    views, rejected, descriptors = {}, {}, []
    metadata = {}
    for folder in sorted(path for path in Path(root).iterdir() if path.is_dir()):
        if not (folder/'first.png').exists() and not (folder/'second.png').exists():
            continue
        doc = _record(folder)
        images = []
        for name in ('first.png', 'second.png'):
            path = folder / name
            # OpenCV's Windows filename decoder can lose non-ASCII directories.
            if not path.is_file() or not path.stat().st_size:
                break
            img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_GRAYSCALE)
            if img is None:
                break
            if img.shape != SIZE[::-1]:
                raise ValueError(f'{path} wrong resolution. Expected per-eye 640x480')
            images.append(img)
        if len(images) != 2:
            rejected[folder.name] = 'missing_or_corrupt_png'
            continue
        points = [detect(img) for img in images]
        reason, desc = check_pair(*points, descriptors)
        if reason:
            rejected[folder.name] = reason
            continue
        if doc is not None:
            if 'descriptor' in doc:
                # Disallow e.g. two valid images that were swapped on disk.
                distance = np.abs(np.stack((desc, desc[:, ::-1])) - doc['descriptor'])
                if distance.max(axis=(1, 2, 3)).min() > 6:
                    raise ValueError(f'{folder} corners disagree with capture metadata')
            metadata[folder.name] = (doc['timestamp_us'], doc['frame_id'])
        views[folder.name] = _aligned(*points)
        descriptors.append(desc)
    by_time = sorted(metadata.values())
    for (t0, f0), (t1, f1) in zip(by_time, by_time[1:]):
        if t1 <= t0 or not 0 < ((f1-f0) & 0xffffffff) < 0x80000000:
            raise ValueError('duplicate or inconsistent frame_id/timestamp_us')
    if report is not None:
        report['profile5_timestamp_us_frame_id'] = metadata
        report['missing_metadata'] = sorted(set(views) - set(metadata))
    return views, rejected


def _fit(train):
    eyes = list(zip(*train.values()))
    boards = [TARGET] * len(train)
    # A half-width crop can place cx close to an edge. Estimate each camera
    # independently first, then jointly refine with a common stereo transform.
    criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 80, 1e-8)
    intrinsics = []
    for pixels in eyes:
        _, k, d, _, _ = cv2.calibrateCamera(
            boards, pixels, SIZE, None, None, flags=cv2.CALIB_USE_LU, criteria=criteria)
        intrinsics.extend([k, d])
    solution = cv2.stereoCalibrateExtended(
        boards, *eyes, *intrinsics, SIZE, None, None,
        flags=cv2.CALIB_USE_INTRINSIC_GUESS | cv2.CALIB_USE_LU, criteria=criteria)
    rms, k1, d1, k2, d2, r, t = solution[:7]
    per_view = np.max(solution[-1].reshape(len(train), -1), axis=1)
    if not np.isfinite(rms) or not np.isfinite(per_view).all():
        raise ValueError('non-finite stereo solution')
    rect = cv2.stereoRectify(k1, d1, k2, d2, SIZE, r, t, flags=cv2.CALIB_ZERO_DISPARITY)
    model = dict(K1=k1, D1=d1, K2=k2, D2=d2, R=r, T=t,
                 R1=rect[0], R2=rect[1], P1=rect[2], P2=rect[3], Q=rect[4])
    if not all(np.isfinite(m).all() for m in model.values()):
        raise ValueError('non-finite rectification')
    return model, float(rms), dict(zip(train, map(float, per_view)))


def _diversity(train, model):
    points = np.stack([a[:, 0, :] for a, _ in train.values()])
    normals = []
    for p in points:
        ok, rot, _ = cv2.solvePnP(TARGET, p, model['K1'], model['D1'])
        if not ok:
            raise ValueError('chessboard pose failed')
        normals.append(cv2.Rodrigues(rot)[0][:, 2])
    # Direction of the board normal is invariant to a 180 degree corner reorder.
    normals = np.array(normals)
    angles = np.rad2deg(np.arctan2(normals[:, :2], normals[:, 2:]))
    # Use a periodic difference because a flipped normal may straddle -180/180.
    angles = np.rad2deg(np.unwrap(np.deg2rad(angles), axis=0))
    center_span = np.ptp(points.mean(axis=1), axis=0)
    tilt_span = np.ptp(angles, axis=0)
    hull = cv2.convexHull(points.reshape(-1, 2))
    return dict(center_span_px=center_span.tolist(), tilt_span_deg=tilt_span.tolist(),
                coverage=float(cv2.contourArea(hull) / np.prod(SIZE)))


def _validate(pair, model):
    rect = [cv2.undistortPoints(p.astype('float64'), model['K'+i], model['D'+i],
                                R=model['R'+i], P=model['P'+i]).reshape(-1, 2)
            for i, p in zip(('1', '2'), pair)]
    a, b = rect
    cloud = cv2.triangulatePoints(model['P1'], model['P2'], a.T.copy(), b.T.copy())
    if np.any(np.abs(cloud[3]) < 1e-9):
        raise ValueError('holdout has zero disparity')
    xyz = (model['R1'].T @ (cloud[:3] / cloud[3])).T
    if not np.isfinite(xyz).all() or np.min(xyz[:, 2]) <= 0:
        raise ValueError('holdout depth invalid')
    grid = xyz.reshape(6, 9, 3)
    # Use the 200 mm rows and 125 mm columns rather than individual noisy steps.
    rows = np.linalg.norm(grid[:, -1] - grid[:, 0], axis=1)
    cols = np.linalg.norm(grid[-1] - grid[0], axis=1)
    errors = abs(np.r_[rows/(8*PITCH), cols/(5*PITCH)] - 1)
    return dict(vertical_p95_px=float(np.percentile(abs(a[:, 1]-b[:, 1]), 95)),
                span_error_p95=float(np.percentile(errors, 95)),
                median_depth_mm=float(np.median(xyz[:, 2])))


def calibrate(views, report):
    """Fit without the holdout. Return only a deployment-ready model on success."""
    if len(views) < MIN_PAIRS:
        raise ValueError(f'only {len(views)} distinct stereo views, need {MIN_PAIRS} or more')
    holdout = {k: p for j, (k, p) in enumerate(views.items()) if j % 5 == 4}
    train = {k: p for k, p in views.items() if k not in holdout}
    report.update(holdout_ids=list(holdout), rejected_train_rms_px={})
    model, rms, errors = _fit(train)
    # A single removal pass is limited to gross training outliers. Never remove
    # hard holdout views or feed their scores back to either the fit or the split.
    scores = np.array(list(errors.values()))
    med = np.median(scores)
    gate = max(1., med + 4.5 * 1.4826 * np.median(abs(scores - med)))
    bad = {k: v for k, v in errors.items() if v > gate}
    if bad:
        report['rejected_train_rms_px'] = bad
        if len(bad) > .2 * len(train) or len(train)-len(bad) < MIN_TRAIN:
            raise ValueError('too many noisy training pairs, collect more sharp stills')
        train = {k: p for k, p in train.items() if k not in bad}
        model, rms, errors = _fit(train)
    report.update(train_ids=list(train), stereo_rms_px=rms, train_worst_eye_rms_px=errors,
                  baseline_mm=float(np.linalg.norm(model['T'])), T_mm=model['T'].ravel().tolist())
    if model['T'][0, 0] <= 0 or model['P2'][0, 3] <= 0:
        raise ValueError('expected horizontal R then L in DDR, check eye order')
    diversity = _diversity(train, model)
    report['diversity'] = diversity
    checks = {name: _validate(pair, model) for name, pair in holdout.items()}
    report['holdout'] = checks
    failed = []
    if (np.any(np.array(diversity['center_span_px']) < [105, 65])
            or diversity['coverage'] < .32):
        failed.append('move chessboard across left/right/top/bottom regions')
    if min(diversity['tilt_span_deg']) < 12:
        failed.append('tilt chessboard in both directions around both axes')
    if rms > 1.2:
        failed.append('high stereo RMS')
    if max(d['vertical_p95_px'] for d in checks.values()) > 1.5:
        failed.append('high holdout epipolar error')
    if max(d['span_error_p95'] for d in checks.values()) > .10:
        failed.append('holdout reconstructed board size error')
    if failed:
        raise ValueError('; '.join(failed))
    model.update(image_size=np.array(SIZE), ids=np.array(list(train)), square_mm=PITCH,
                 eye_order=np.array(['R', 'L']), holdout_ids=np.array(list(holdout)))
    return model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pairs', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    cv2.setNumThreads(4)
    npz = args.output
    if npz.suffix != '.npz' or npz.exists():
        parser.error('provide a new .npz output path, existing calibrations are protected')
    npz.parent.mkdir(parents=True, exist_ok=True)
    report = dict(image_size=list(SIZE), square_mm=PITCH, eye_order=['R', 'L'],
                  opencv=cv2.__version__, passed=False)
    try:
        views, rejected = collect(args.pairs, report)
        report.update(usable=len(views), rejected=rejected)
        model = calibrate(views, report)
        with npz.open('xb') as fp:
            np.savez(fp, **model)
        report['passed'] = True
    except (ValueError, cv2.error, OSError) as exc:
        report['error'] = str(exc)
        raise SystemExit(str(exc)) from exc
    finally:
        npz.with_suffix('.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print('PASS', npz, 'train', len(model['ids']), 'holdout', len(model['holdout_ids']),
          'rms_px', round(report['stereo_rms_px'], 3), 'baseline_mm', round(report['baseline_mm'], 2))


if __name__ == '__main__':
    main()
