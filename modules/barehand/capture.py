"""PC camera relay. Single board connection. Preview and inference are independent."""

import argparse
import http.server
import json
import socket
import threading
import time
from pathlib import Path

import cv2
import numpy as np
from wire import HEADER, receive

HTML = """<!doctype html><html lang=zh><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>裸手双目 · PianoMotion</title>
<style>body{background:#0e2031;color:#eef7fb;font:18px Microsoft Yahei,sans-serif;margin:3vh auto;max-width:1050px;padding:0 18px}
b{color:#54e1bd}h2{font-size:24px}img{width:100%;border-radius:12px}small{color:#acc0d5}button{font:inherit;background:#54e1bd;border:0;padding:12px 26px;border-radius:8px;color:#0b2831;cursor:pointer}button:disabled{opacity:.45}
#prompt{padding:16px 0;color:#ffd374;font-size:22px}</style>
<h2>PianoMotion　<b>双目裸手实验</b></h2>
<div id=info></div><p><img id=viewpic alt="等待相机预览"></p>
<small>左图为硬件 R，右图为硬件 L。让两幅图都看清两只手和手腕，手背朝上，指尖朝画面上方，左右手稍分开。预览约 10 Hz。</small>
<div id=prompt></div><button id=go onclick="go.disabled=true;fetch('/start',{method:'POST'})">开始采集</button>
<script>async function update(){try{let d=await (await fetch('/state')).json();info.innerHTML='双目输入 <b>'+d.hz+' Hz</b>　'+d.count+' 对　'+d.model;document.getElementById('prompt').textContent=d.prompt;go.disabled=d.busy||!d.ok;if(d.ok)viewpic.src='/frame?t='+Date.now()}catch(e){document.getElementById('prompt').textContent="预览连接中断";go.disabled=true}setTimeout(update,120)}update()</script></html>""".encode()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="192.168.137.99")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--port", type=int, default=18766)
    ap.add_argument(
        "--cnn", action="store_true", help="expect BN01 stream and display PL tiles"
    )
    ap.add_argument("--upright", action="store_true", help="skip vertical display flip")
    ap.add_argument(
        "--snapshot",
        action="store_true",
        help="write occasional preview.jpg for diagnostics",
    )
    a = ap.parse_args()
    html = HTML
    if a.cnn:
        html = (
            HTML.decode()
            .replace("双目裸手实验", "FPGA 手部区域检查")
            .replace(
                "让两幅图都看清两只手和手腕，手背朝上，指尖朝画面上方，左右手稍分开。",
                "绿色是板端候选区域。请在两眼中放入一只完整的手，手背朝镜头，指尖朝上。",
            )
            .encode()
        )
    out = a.out
    out.mkdir(exist_ok=True, parents=True)
    cv2.setNumThreads(1)
    frames = 0
    last = None
    preview = b""
    begin = None
    file = None
    maps = None
    done = ""
    hz = 0
    when = 0
    label = ""
    lock = threading.Lock()

    def transmit():
        nonlocal label
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 47129))
            listener.listen(1)
            while True:
                c, _ = listener.accept()
                c.settimeout(2)
                seen = None
                try:
                    while True:
                        with lock:
                            data = last
                        if not data or seen == data[0]:
                            time.sleep(0.0008)
                            continue
                        seen = data[0]
                        c.sendall(HEADER.pack(b"BH01", *data[:3]))
                        c.sendall(data[3])
                except OSError:
                    c.close()

    class UI(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def answer(self, body, mime="text/plain"):
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def do_POST(self):
            nonlocal begin
            if self.path != "/start" or self.headers.get("Origin") not in (
                "http://127.0.0.1:" + str(a.port),
                "http://localhost:" + str(a.port),
            ):
                return self.send_error(403)
            with lock:
                if begin is None and time.monotonic() - when < 1:
                    begin = time.monotonic() + 3
            self.answer(b"OK")

        def do_GET(self):
            if self.path == "/":
                return self.answer(html, "text/html; charset=utf-8")
            if self.path.startswith("/frame"):
                return self.answer(preview, "image/jpeg")
            if self.path != "/state":
                return self.send_error(404)
            now = time.monotonic()
            with lock:
                b = begin
            ok = now - when < 1
            msg = done or "双手准备好后点下方按钮，3 秒后开始。"
            if b is not None:
                t = now - b
                msg = (
                    (
                        "准备，双手平放"
                        if t < 0
                        else "两手稍分开，十指伸直静止"
                        if t < 5
                        else "两手缓慢平移，保持指尖完整"
                        if t < 10
                        else "手腕不动，像弹琴一样轮流轻抬、落指"
                    )
                    + "　"
                    + str(
                        max(
                            0,
                            int(
                                (0 if t < 0 else 5 if t < 5 else 10 if t < 10 else 16)
                                - t
                                + 0.99
                            ),
                        )
                    )
                    + " 秒"
                )
            if a.cnn:
                msg = (
                    msg.replace("双手准备好", "单手准备好")
                    .replace("双手平放", "单手平放")
                    .replace("两手稍分开，十指", "五指稍微分开，")
                    .replace("两手缓慢平移", "整只手缓慢平移")
                )
            if not ok:
                msg = "相机未就绪"
            self.answer(
                json.dumps(
                    {
                        "ok": ok,
                        "busy": b is not None,
                        "prompt": msg,
                        "hz": hz,
                        "count": frames,
                        "model": label,
                    }
                ).encode(),
                "application/json",
            )

    ui = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), UI)
    threading.Thread(target=ui.serve_forever, daemon=True).start()
    threading.Thread(target=transmit, daemon=True).start()
    with socket.create_connection((a.host, 47128), timeout=18) as sock:
        start = render = 0
        count = 0
        try:
            while not (out / "stop").exists():
                if a.cnn:
                    data, mask = receive(sock, cnn=True)
                else:
                    data = receive(sock)
                now = time.monotonic()
                when = now
                with lock:
                    last = data
                frames += 1
                count += 1
                if now - start >= 2:
                    hz = round(count / (now - start), 2)
                    start = now
                    count = 0
                if begin is not None and now >= begin:
                    if not file:
                        dst = out / ("take-" + time.strftime("%Y%m%d-%H%M%S") + ".raw")
                        print("BEGIN", dst, flush=True)
                        file = dst.open("xb", buffering=4 * 1024 * 1024)
                        if a.cnn:
                            maps = dst.with_suffix(".bhn").open("xb")
                        saved = 0
                    file.write(HEADER.pack(b"BH01", *data[:3]))
                    file.write(data[3])
                    if maps:
                        maps.write(HEADER.pack(b"BM01", *data[:3]))
                        maps.write(np.packbits(mask, bitorder="little"))
                    saved += 1
                    if now - begin >= 16:
                        file.close()
                        file = None
                        if maps:
                            maps.close()
                            maps = None
                        done = "已完成，共 " + str(saved) + " 对。可以放下手。"
                        print("DONE", dst, saved, flush=True)
                        with lock:
                            begin = None
                if now - render > 0.1:
                    render = now
                    image = cv2.cvtColor(data[3], cv2.COLOR_BGR5652BGR)
                    if a.cnn:
                        label = f"PL 手部候选格　R {mask[:, :80].sum()}　L {mask[:, 80:].sum()}"
                        tiles = cv2.resize(
                            mask,
                            (image.shape[1], image.shape[0]),
                            interpolation=cv2.INTER_NEAREST,
                        )
                        image = cv2.addWeighted(
                            image,
                            1.0,
                            cv2.merge([tiles * 42, tiles * 90, tiles * 9]),
                            1.0,
                            0.0,
                        )
                    if not a.upright:
                        image = cv2.flip(image, 0)
                    preview = cv2.imencode(".jpg", image, [1, 90])[1].tobytes()
                    if a.snapshot and (
                        frames == 1
                        or frames % 60 == 0
                        or not (out / "preview.jpg").exists()
                    ):
                        (out / "preview.jpg").write_bytes(preview)
        finally:
            if file:
                file.close()
            if maps:
                maps.close()
            ui.shutdown()


if __name__ == "__main__":
    main()
