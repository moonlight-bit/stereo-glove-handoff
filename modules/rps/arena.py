"""Single-board RPS host. HTTP only exposes the game and in-memory last round."""

import argparse
import base64
import json
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import ThreadingMixIn

import cv2
import numpy as np
from duel import Duel
from vision import Model, evidence

HERE = Path(__file__).resolve().parent


class HTTP(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def verify_request(self, sock, addr):
        return addr[0] == self.peer


class Feed:
    def __init__(self, source):
        self.changed = threading.Condition()
        self.current = None
        self.next = threading.Event()
        self.stop = threading.Event()
        self.replay = []
        self.source = source
        self.html = (HERE / "index.html").read_bytes()
        self.clients = 0

    def publish(self, state):
        with self.changed:
            self.current = state
            self.changed.notify_all()


class Web(BaseHTTPRequestHandler):
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def answer(self, payload, mime="application/json", code=200):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        f = self.server.feed
        if (
            self.headers.get("Host") != self.server.address_text
            or self.path not in ("/go", "/stop")
            or self.headers.get("Origin") != "http://" + self.server.address_text
        ):
            return self.send_error(403)
        with f.changed:
            if self.path == "/stop":
                f.stop.set()
                return self.answer(b"{}")
            if (
                f.current is None
                or f.current["phase"] not in ("idle", "result")
                or f.next.is_set()
            ):
                return self.answer(b"{}", code=409)
            f.next.set()
        return self.answer(b"{}")

    def do_GET(self):
        f = self.server.feed
        if self.headers.get("Host") != self.server.address_text:
            return self.send_error(403)
        if self.path == "/":
            return self.answer(f.html, "text/html; charset=utf-8")
        if self.path == "/state":
            state = f.current or {}
            return self.answer(
                json.dumps({k: v for k, v in state.items() if k != "jpeg"}).encode()
            )
        if self.path == "/replay":
            return self.answer(json.dumps(f.replay, separators=(",", ":")).encode())
        if self.path != "/live":
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        last = None
        self.connection.settimeout(1.5)
        with f.changed:
            f.clients += 1
        try:
            while not f.stop.is_set():
                with f.changed:
                    f.changed.wait_for(
                        lambda last=last: f.current is not last or f.stop.is_set(), 1
                    )
                    state = f.current
                if state is last:
                    continue
                last = state
                self.wfile.write(
                    b"data:"
                    + json.dumps(state, separators=(",", ":")).encode()
                    + b"\n\n"
                )
                self.wfile.flush()
        except OSError:
            pass
        finally:
            with f.changed:
                f.clients -= 1


def preview(buf):
    # Only convert the displayed half on preview frames. Never convert the
    # other eye, or block the DMA loop encoding full-size stereo images.
    pixels = buf.view(np.uint8).reshape(120, 320, 2)[:, :160]
    frame = cv2.cvtColor(pixels, cv2.COLOR_BGR5652BGR)
    return base64.b64encode(cv2.imencode(".jpg", frame, [1, 86])[1]).decode("ascii")


def loop(pairs, model, feed, seconds, log):
    game = Duel()
    first = last_emit = last_jpg = 0
    freq = deque(maxlen=120)
    costs = deque(maxlen=120)
    trace = []
    history = []
    seq0 = 0
    begin = time.monotonic()
    n = 0
    max_cost = 0
    previous = None
    for seq, stamp, buf, mask in pairs:
        start = time.monotonic()
        if feed.stop.is_set() or (seconds and start - begin > seconds):
            break
        if not first:
            first = stamp
            seq0 = seq
        n += 1
        if feed.next.is_set() and game.start():
            trace = []
            history = []
            feed.replay = []
            max_cost = 0
            round_first = stamp
            round_n = n
        label, conf, boxes, binary = (
            model.from_pl(mask) if feed.source == "RPS1" else model.detect(buf, mask)
        )
        present, eligible, area = evidence(boxes, binary)
        t = stamp - game.t0 if game.t0 is not None else None
        phase = game.update(seq, stamp, label, conf, present, eligible, area)
        cost = round(1000 * (time.monotonic() - start), 2)
        max_cost = max(max_cost, cost)
        freq.append(stamp)
        costs.append(cost)
        locked = getattr(game, "lock_seq", None) == seq
        changed = phase != previous or locked
        previous = phase
        if t is not None and t >= game.GO - 600000:
            trace.append(
                [
                    int(t - game.GO),
                    seq,
                    label,
                    round(conf, 3),
                    int(present),
                    int(eligible),
                    area,
                    [int(model.detail[0])]
                    + [round(float(d), 1) for d in model.detail[1]]
                    if model.detail
                    else [],
                    boxes,
                ]
            )
        save = t is not None and t >= game.GO - 500000
        jpeg = None
        if (feed.clients or save) and (stamp - last_jpg >= 60000 or changed):
            jpeg = preview(buf)
            last_jpg = stamp
            if save:
                history.append(
                    {
                        "ms": round((t - game.GO) / 1000, 1),
                        "seq": seq,
                        "label": label,
                        "locked": locked,
                        "jpeg": jpeg,
                    }
                )
        if game.last_result and t is not None:
            game.last_result["max_ms"] = max_cost
            game.last_result["hz"] = round(
                1e6 * (n - round_n) / max(1, stamp - round_first), 2
            )
            feed.replay = history
            record = {"result": game.last_result, "trace": trace}
            print("ROUND", json.dumps(game.last_result), flush=True)
            if log:
                with log.open("a") as file:
                    file.write(json.dumps(record) + "\n")
        if changed or jpeg or stamp - last_emit >= 32000:
            last_emit = stamp
            rate = round(1e6 * (len(freq) - 1) / max(1, freq[-1] - freq[0]), 1)
            state = {
                "phase": phase,
                "source": feed.source,
                "mode": "entry-v2-span",
                "round": game.round,
                "seq": seq,
                "player": label,
                "score": round(conf, 2),
                "box": boxes[0],
                "ready": game.ready,
                "present": present,
                "entered": game.entry_us is not None,
                "eligible": eligible,
                "hz": rate,
                "gaps": game.gaps,
                "stamp": int(stamp),
                "ms": round(sum(costs) / len(costs), 2),
                "t": None if t is None else (t - game.GO) // 1000,
                "choice": getattr(game, "choice", None),
                "scores": game.scores.copy(),
                "result": game.last_result,
                "lock": None if not getattr(game, "lock_us", None) else game.lock_seq,
                "jpeg": jpeg,
            }
            feed.publish(state)
            if feed.next.is_set() and t is not None:
                feed.next.clear()
    print(
        "STOPPED frames",
        n,
        "gaps",
        game.gaps,
        "seconds",
        round(time.monotonic() - begin, 2),
        "first",
        seq0,
        flush=True,
    )


def recording(path):
    with np.load(str(path)) as data:
        pixels = data["pixels"]
        rows = data["rows"]
        bhn = bool(data["bhn"]) if "bhn" in data.files else False
        masks = (
            np.unpackbits(data["masks"], axis=1, bitorder="little").reshape(-1, 60, 160)
            if bhn
            else None
        )
    tick = time.monotonic()
    i = 0
    while True:
        j = i % len(rows)
        yield (
            i,
            1000000 + round(15625 * i),
            pixels[j],
            None if masks is None else masks[j],
        )
        i += 1
        time.sleep(max(0, tick + i / 64 - time.monotonic()))


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "--rps1",
        action="store_true",
        help="only for a cold-booted RPS1 board, never stock J6",
    )
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--peer", default="127.0.0.1")
    p.add_argument("--port", type=int, default=18769)
    p.add_argument("--model", type=Path, default=HERE / "model.npz")
    p.add_argument("--log", type=Path)
    p.add_argument("--seconds", type=int, default=1800)
    p.add_argument(
        "--offline", type=Path, help="local UI rehearsal with recording, no hardware"
    )
    a = p.parse_args()
    if a.offline and (a.host != "127.0.0.1" or a.peer != "127.0.0.1"):
        p.error("local replay only")
    net = Model(a.model, native=not a.offline)
    if net.version != 2:
        p.error("Entry mode requires a new v2 calibration, see learn.py")
    if a.rps1 and (a.offline or net.bhn):
        p.error("RPS1 requires the matching board and a J6 colour model")
    if not net.span:
        p.error("Rebuild the v2 model with learned area statistics")
    feed = Feed(
        "RPS1" if a.rps1 else "replay" if a.offline else ("BHN1" if net.bhn else "J6")
    )
    with HTTP((a.host, a.port), Web) as http:
        http.feed = feed
        http.peer = a.peer
        http.address_text = a.host + ":" + str(a.port)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        print("HTTP", http.address_text, flush=True)
        try:
            if a.offline:
                loop(recording(a.offline), net, feed, a.seconds, a.log)
            else:
                from camera import camera

                with camera(net.bhn, rps1=a.rps1) as pairs:
                    loop(pairs, net, feed, a.seconds, a.log)
        finally:
            feed.stop.set()
            http.shutdown()


if __name__ == "__main__":
    main()
