"""Independent MediaPipe video streams, original R|L calibration, no inferred depth."""

import argparse
import itertools
import json
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from continuity import TIPS, TipPreview
from wire import HEADER, receive

ROOT = Path(__file__).resolve().parents[2]
CAL = ROOT / "handoff/calibration/stereo_vga5.npz"


def reject_nested(pairs, eyes):
    """Suppress a miniature hand hallucinated on the other hand's fingers.

    Require compatible depth, a marked palm scale difference and a small
    hand centred near an existing fingertip. Do not trust handedness alone.
    """
    if len(pairs) != 2:
        return pairs
    z = [float(np.median(p[2][p[3], 2])) for p in pairs]
    if min(z) < 0.75 * max(z):
        return pairs
    votes = []
    for side in (0, 1):
        points = [eyes[side][p[side]][0] for p in pairs]
        size = [
            max(np.linalg.norm(u[0] - u[9]), np.linalg.norm(u[5] - u[17]))
            for u in points
        ]
        big = int(size[1] > size[0])
        small = 1 - big
        if size[small] >= 0.60 * size[big]:
            continue
        center = np.mean(points[small][[0, 5, 9, 13, 17]], axis=0)
        dist = np.linalg.norm(points[big][TIPS] - center, axis=1).min()
        if dist < 0.60 * size[big]:
            votes.append(big)
    if votes and len(set(votes)) == 1:
        return [pairs[votes[0]]]
    return pairs


def read(path):
    with path.open("rb") as f:
        while True:
            b = f.read(HEADER.size)
            if not b:
                break
            if len(b) != HEADER.size:
                raise EOFError("truncated BH01 header")
            tag, seq, us, k = HEADER.unpack(b)
            if tag != b"BH01" or k not in [1, 2]:
                raise ValueError("bad recording")
            raw = f.read(1228800 // k**2)
            if len(raw) != 1228800 // k**2:
                raise EOFError("truncated BH01 body")
            yield (
                seq,
                us,
                k,
                np.frombuffer(raw, np.uint8).reshape(480 // k, 1280 // k, 2),
            )


def replay(path, pace):
    prev = None
    for item in read(path):
        seq, us, k, _buf = item
        if prev is not None:
            diff = (seq - prev[0]) & 0xFFFFFFFF
            if not 0 < diff < 0x80000000 or us <= prev[1]:
                raise ValueError("recording out of order")
            if k != prev[2]:
                raise ValueError("size changed mid-recording")
        else:
            origin = us
            start = time.perf_counter()
        prev = (seq, us, k)
        t = time.perf_counter()
        if pace:
            t = start + (us - origin) * 1e-6
            delay = t - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
        yield (*item, t)


def live(seconds, viewer):
    # Always drain the socket. Keep a bounded queue for short jitter bursts.
    import threading
    from collections import deque

    lock = threading.Condition()
    buf = deque(maxlen=3)

    def drain():
        try:
            with socket.create_connection(("127.0.0.1", 47129), timeout=5) as sock:
                while not stop.is_set():
                    msg = receive(sock)
                    with lock:
                        buf.append((*msg, time.perf_counter()))
                        lock.notify()
        except (EOFError, OSError, ValueError) as e:
            with lock:
                buf.append(e)
                lock.notify()

    stop = threading.Event()
    threading.Thread(target=drain, daemon=True).start()
    try:
        end = time.perf_counter() + seconds
        while time.perf_counter() < end or (
            viewer
            and viewer.begin is not None
            and time.perf_counter() < viewer.begin + 17
        ):
            with lock:
                lock.wait_for(lambda: buf)
                item = buf.popleft()
            if isinstance(item, Exception):
                raise item
            yield item
    finally:
        stop.set()


class Eye:
    def __init__(self, path, threads, conf, hands):
        import mediapipe as mp

        self.mp = mp
        v = mp.tasks.vision
        self.det = v.HandLandmarker.create_from_options(
            v.HandLandmarkerOptions(
                base_options=mp.tasks.BaseOptions(
                    model_asset_buffer=path.read_bytes(), cpu_num_threads=threads
                ),
                running_mode=v.RunningMode.VIDEO,
                num_hands=hands,
                min_hand_detection_confidence=conf,
                min_hand_presence_confidence=conf,
                min_tracking_confidence=0.45,
            )
        )

    def close(self):
        self.det.close()

    def process(self, image, ms, k):
        x = self.mp.Image(
            image_format=self.mp.ImageFormat.SRGB, data=np.ascontiguousarray(image)
        )
        res = self.det.detect_for_video(x, ms)
        hands = []
        for pts, side in zip(res.hand_landmarks, res.handedness):
            uv = np.array([[p.x * 640, 480 - k - p.y * 480] for p in pts], np.float64)
            hands.append((uv, side[0].category_name, side[0].score))
        return hands


class Stereo:
    def __init__(self, cal=CAL):
        with np.load(cal) as d:
            if tuple(d["eye_order"]) != ("R", "L") or tuple(d["image_size"]) != (
                640,
                480,
            ):
                raise ValueError("expected J6 R|L 640x480 calibration")
            self.views = [
                tuple(d[k + i] for k in ("K", "D", "R", "P")) for i in ("1", "2")
            ]
        self.p = self.views[0][3]
        self.fb = self.views[1][3][0, 3]
        self.delta = self.views[1][3][0, 2] - self.p[0, 2]

    def rectify(self, i, uv):
        k, d, r, p = self.views[i]
        return cv2.undistortPoints(uv.reshape(-1, 1, 2), k, d, R=r, P=p).reshape(
            -1, 21, 2
        )

    def triangulate(self, right, left):
        disp = left[..., 0] - right[..., 0] - self.delta
        dy = np.abs(left[..., 1] - right[..., 1])
        p = self.p
        z = self.fb / np.maximum(disp, 1e-6)
        xyz = (
            np.stack(
                (
                    (right[..., 0] - p[0, 2]) * z / p[0, 0],
                    ((right[..., 1] + left[..., 1]) * 0.5 - p[1, 2]) * z / p[1, 1],
                    z,
                ),
                axis=-1,
            )
            @ self.views[0][2]
        )
        return (
            xyz,
            dy,
            (dy <= 2.5) & (xyz[..., 2] > 140) & (xyz[..., 2] < 850) & (disp > 0),
        )

    def refine(self, buf, k, r, l):
        """LK from R to L seeded by L landmarks. Never force matches onto an epipolar line."""
        gray = cv2.cvtColor(buf, cv2.COLOR_BGR5652GRAY)
        a, b = np.hsplit(gray, 2)

        # Reduce the effect of independent auto-exposure on brightness constancy.
        def norm(x):
            return cv2.addWeighted(x, 1.0, cv2.GaussianBlur(x, (13, 13), 3), -1.0, 128)

        a, b = norm(a), norm(b)
        u = (r / k).astype(np.float32).reshape(-1, 1, 2)
        v = (l / k).astype(np.float32).reshape(-1, 1, 2)
        pars = {
            "winSize": (13, 13),
            "maxLevel": 1,
            "flags": cv2.OPTFLOW_USE_INITIAL_FLOW,
            "criteria": (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 12, 0.04),
        }
        q, ok, err = cv2.calcOpticalFlowPyrLK(a, b, u, v.copy(), **pars)
        back, valid, _ = cv2.calcOpticalFlowPyrLK(b, a, q, u.copy(), **pars)
        good = (ok.ravel() != 0) & (valid.ravel() != 0) & (err.ravel() < 11)
        good &= np.linalg.norm((q - v)[:, 0], axis=1) * k < 14
        good &= np.linalg.norm((back - u)[:, 0], axis=1) * k < 2.2
        return (q * k).reshape(l.shape).astype(np.float64), good.reshape(l.shape[:-1])

    def pair(self, eyes, buf=None, k=2):
        if not all(eyes):
            return []
        r, l = [np.stack([h[0] for h in hs]) for hs in eyes]
        rr, ll = self.rectify(0, r), self.rectify(1, l)
        xyz, dy, ok = self.triangulate(rr[:, None], ll[None, :])

        def ins(pts):
            return np.all((pts >= 0) & (pts < [640, 480]), axis=2)

        valid = ins(r)[:, None] & ins(l)[None, :]
        ok &= valid
        # Establish hand candidates before running flow. A hand with extensive
        # clipping may have only a few reliable MP points in both views.
        if buf is not None:
            candidates = np.argwhere(
                (ok.sum(axis=2) >= 3) & (np.median(dy, axis=2) < 12)
            )
            if len(candidates):
                rows, cols = candidates.T
                q, tracked = self.refine(buf, k, r[rows], l[cols])
                corr = self.rectify(1, q)
                pts, res, mask = self.triangulate(rr[rows], corr)
                disp = ll[cols, :, 0] - rr[rows, :, 0] - self.delta
                center = np.median(disp, axis=1)[:, None]
                near = np.abs(
                    (corr[..., 0] - rr[rows, :, 0] - self.delta) - center
                ) < np.maximum(12, 0.26 * center)
                use = tracked & ins(q) & mask & near & valid[rows, cols]
                for index, (i, j) in enumerate(candidates):
                    sel = use[index]
                    xyz[i, j, sel] = pts[index, sel]
                    dy[i, j, sel] = res[index, sel]
                    ok[i, j, sel] = True
        # One-to-one assignment of whole hands by geometric support, then residual.
        opts = [
            (i, j) for i in range(len(r)) for j in range(len(l)) if ok[i, j].sum() >= 8
        ]
        sets = [
            a
            for n in (1, 2)
            for a in itertools.combinations(opts, n)
            if len({i for i, j in a}) == len({j for i, j in a}) == n
        ]
        if not sets:
            return []

        def score(a):
            return (
                len(a),
                sum(int(ok[i, j].sum()) for i, j in a),
                -sum(float(np.median(dy[i, j])) for i, j in a),
            )

        chosen = max(sets, key=score)
        return reject_nested(
            [(i, j, xyz[i, j], ok[i, j], dy[i, j]) for i, j in chosen], eyes
        )


def metrics(rows):
    a = np.array(rows)
    if len(a) < 2:
        return {}
    dur = (a[-1, 1] - a[0, 1]) * 1e-6
    span = a[-1, 2] - a[0, 2]

    def freq(m):
        return round(float(m[1:].sum() / span), 2)

    def src(m):
        return round(float(m[1:].sum() / dur), 2)

    return {
        "n": len(a),
        "board_seconds": round(float(dur), 3),
        "elapsed": round(float(span), 3),
        "input_gaps": int(
            sum(
                ((int(y[0]) - int(x[0])) & 0xFFFFFFFF) - 1
                for x, y in itertools.pairwise(rows)
            )
        ),
        "hz": round(float((len(a) - 1) / span), 2),
        "source_hz": round(float((len(a) - 1) / dur), 2),
        "source_paired1_hz": src(a[:, 7] >= 1),
        "source_paired2_hz": src(a[:, 7] == 2),
        "source_tips5_hz": src(a[:, 11] >= 1),
        "source_full_tips_hz": src(a[:, 9] == 10),
        "preview5": int(a[:, 12].sum()),
        "preview5_hz": freq(a[:, 12] > 0),
        "preview10_hz": freq(a[:, 13] > 0),
        "ms_p50_p95": np.percentile(a[:, 3], [50, 95]).round(2).tolist(),
        "seen1": int((a[:, 6] >= 1).sum()),
        "paired1": int((a[:, 7] >= 1).sum()),
        "paired1_hz": freq(a[:, 7] >= 1),
        "tips5": int((a[:, 11] >= 1).sum()),
        "tips5_hz": freq(a[:, 11] >= 1),
        "R2": int((a[:, 4] == 2).sum()),
        "L2": int((a[:, 5] == 2).sum()),
        "both2": int((a[:, 6] == 2).sum()),
        "both2_hz": freq(a[:, 6] == 2),
        "paired2": int((a[:, 7] == 2).sum()),
        "paired2_hz": freq(a[:, 7] == 2),
        "mean_landmarks": round(float(a[:, 8].mean()), 2),
        "mean_tips": round(float(a[:, 9].mean()), 2),
        "full_tips": int((a[:, 9] == 10).sum()),
        "full_tips_hz": freq(a[:, 9] == 10),
        "full42": int((a[:, 8] == 42).sum()),
        "full42_hz": freq(a[:, 8] == 42),
        "two_id": int((a[:, 10] == 1).sum()),
        "named10_hz": freq((a[:, 9] == 10) & (a[:, 10] == 1)),
    }


def overlay(bgr, eyes, pairs, step):
    frame = cv2.resize(cv2.flip(bgr, 0), (1280, 480))
    for side, hands in enumerate(eyes):
        for idx, (uv, name, score) in enumerate(hands):
            pair = next((a for a in pairs if a[side] == idx), None)
            pts = np.rint((uv * [1, -1]) + [640 * side, 480 - step]).astype(np.int32)
            cv2.polylines(
                frame,
                [
                    pts[path]
                    for path in [
                        [0, 1, 2, 3, 4],
                        [0, 5, 6, 7, 8],
                        [5, 9, 10, 11, 12],
                        [9, 13, 14, 15, 16],
                        [13, 17, 18, 19, 20],
                        [17, 0],
                    ]
                ],
                False,
                (240, 200, 50),
                2,
                cv2.LINE_AA,
            )
            for j, xy in enumerate(pts):
                ok = pair is not None and pair[3][j]
                cv2.circle(
                    frame,
                    tuple(xy),
                    6 if j in TIPS else 3,
                    (70, 245, 130) if ok else (0, 80, 255),
                    -1,
                )
            cv2.putText(
                frame,
                name + f" {score:.2f}",
                tuple(pts[0]),
                0,
                0.55,
                (0, 240, 255),
                2,
            )
    return frame


def pipeline(a, viewer):
    from collections import deque

    source = replay(a.input, a.pace) if a.input else live(a.seconds, viewer)
    dets = []
    queue = deque()

    def finish(job):
        idx, data, futures = job
        eyes = [f.result() for f in futures]
        return idx, data, eyes

    try:
        with ThreadPoolExecutor(max_workers=a.lanes * 2) as pool:
            for _ in range(a.lanes):
                dets.append(
                    [Eye(a.model, a.threads, a.conf, a.hands) for _ in range(2)]
                )
            for idx, data in enumerate(source):
                if idx < a.offset:
                    continue
                if a.limit and idx >= a.offset + a.limit:
                    break
                _seq, us, k, buf, _t = data
                image = cv2.flip(cv2.cvtColor(buf, cv2.COLOR_BGR5652RGB), 0)
                lane = dets[idx % a.lanes]
                futures = [
                    pool.submit(d.process, im, us // 1000, k)
                    for d, im in zip(lane, np.hsplit(image, 2))
                ]
                queue.append((idx, data, futures))
                if len(queue) >= a.lanes:
                    yield finish(queue.popleft())
            while queue:
                yield finish(queue.popleft())
            yield None
    finally:
        for lane in dets:
            for d in lane:
                d.close()


def evaluate(a):
    cv2.setNumThreads(1)
    stereo = Stereo()
    preview = TipPreview(*stereo.views[0][:2])
    est = []
    out = a.out
    out.mkdir(exist_ok=True, parents=True)
    rows = []
    events = []
    labels = []
    assignments = []
    xy = []
    viewer = None
    if a.view:
        if a.input:
            raise ValueError("viewer needs live input")
        from viewer import Viewer

        viewer = Viewer(a.view)
    src = pipeline(a, viewer)
    try:
        for item in src:
            if item is None:
                break
            idx, (seq, us, k, buf, t), eyes = item
            pairs = stereo.pair(eyes, buf if a.refine else None, k)
            known = (
                len(pairs) == 2
                and all(eyes[0][i][1] == eyes[1][j][1] for i, j, *_ in pairs)
                and len({h[1] for h in eyes[0]}) == 2
            )
            n = sum(int(p[3].sum()) for p in pairs)
            tips = sum(int(p[3][TIPS].sum()) for p in pairs)
            xyz = np.full((2, 21, 3), np.nan)
            uv = np.full((2, 2, 21, 2), np.nan)
            names = [["", ""], ["", ""]]
            for s, hs in enumerate(eyes):
                for i, (pts, name, conf) in enumerate(hs):
                    uv[s, i] = pts
                    names[s][i] = name
            for i, j, p, valid, dy in pairs:
                xyz[i, valid] = p[valid]
            assigned = np.full(2, -1, dtype=np.int8)
            for i, j, *_ in pairs:
                assigned[i] = j
            assignments.append(assigned)
            events.append(xyz)
            labels.append(names)
            xy.append(uv)
            shown = preview.step(us, uv[0], xyz, names[0])
            est.append(shown)
            enough = np.isfinite(shown[:, :, 2]).all(axis=1)
            now = time.perf_counter()
            rows.append(
                [
                    seq,
                    us,
                    now,
                    1000 * (now - t),
                    len(eyes[0]),
                    len(eyes[1]),
                    min(map(len, eyes)),
                    len(pairs),
                    n,
                    tips,
                    int(known),
                    int(any(p[3][TIPS].all() for p in pairs)),
                    int(enough.any()),
                    int(enough.all()),
                ]
            )
            if viewer and viewer.update(
                rows,
                lambda buf=buf, eyes=eyes, pairs=pairs, k=k: overlay(
                    cv2.cvtColor(buf, cv2.COLOR_BGR5652BGR), eyes, pairs, k
                ),
            ):
                break
            if a.save and idx % a.save == 0:
                vis = overlay(cv2.cvtColor(buf, cv2.COLOR_BGR5652BGR), eyes, pairs, k)
                (out / f"{idx:04d}.jpg").write_bytes(
                    cv2.imencode(".jpg", vis)[1].tobytes()
                )
            if len(rows) % 250 == 0:
                print("progress", len(rows), metrics(rows[-250:])["hz"], flush=True)
    finally:
        if len(rows) > 2:
            report = {
                "all": metrics(rows),
                "config": {
                    "mode": ("paced" if a.pace else "replay") if a.input else "live",
                    "lanes": a.lanes,
                    "threads": a.threads,
                    "limit_hands": a.hands,
                    "refine": a.refine,
                    "conf": a.conf,
                    "step": k,
                },
            }
            if viewer and viewer.begin is not None and rows[-1][2] >= viewer.begin + 16:
                report["trial"] = metrics(
                    [r for r in rows if 0 <= r[2] - viewer.begin < 16]
                )
                report["trial_stages"] = [
                    metrics([r for r in rows if x <= r[2] - viewer.begin < y])
                    for x, y in [(0, 5), (5, 10), (10, 16)]
                ]
                report["trial_begin"] = viewer.begin
            if len(rows) > 50:
                report["warm"] = metrics(rows[25:])
            if a.input:
                start_us = rows[0][1]
                report["stages"] = [
                    metrics([r for r in rows if x <= (r[1] - start_us) * 1e-6 < y])
                    for x, y in [(0, 5), (5, 10), (10, 16)]
                ]
            np.savez(
                out / "track.npz",
                rows=rows,
                xyz=events,
                uv=xy,
                labels=labels,
                left_index=assignments,
                preview_tips=est,
            )
            (out / "report.json").write_text(json.dumps(report, indent=2))
            print("final", report["all"], flush=True)
            if report.get("trial"):
                print("trial", report["trial"], flush=True)
                viewer.finish(report["trial"])
        if viewer:
            viewer.close()
        src.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--model", type=Path, required=True)
    p.add_argument("--input", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--seconds", type=float, default=12)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--threads", type=int, default=2)
    p.add_argument("--save", type=int, default=0)
    p.add_argument("--conf", type=float, default=0.45)
    p.add_argument("--lanes", type=int, choices=range(1, 5), default=1)
    p.add_argument("--hands", type=int, choices=(1, 2), default=2)
    p.add_argument("--refine", action="store_true")
    p.add_argument("--view", type=int, help="local skeleton preview HTTP port")
    p.add_argument(
        "--pace",
        action="store_true",
        help="schedule local recording at source timestamps",
    )
    a = p.parse_args()
    if a.pace and not a.input:
        p.error("--pace requires --input")
    if a.threads < 1 or a.seconds <= 0 or a.offset < 0 or a.limit < 0 or a.save < 0:
        p.error("invalid sampling options")
    evaluate(a)
