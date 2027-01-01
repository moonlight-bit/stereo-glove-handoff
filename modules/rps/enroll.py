"""One user-triggered training take. Original RGB565 subsample and BHN1 decisions."""

import argparse
import http.server as http
import json
import sys
import threading
import time
from pathlib import Path
from socket import create_connection

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "barehand"))
from wire import receive

# Codes 0=fist, 1=V, 2=palm. Negative labels never enter gesture training.
ORDER = [2, 0, 1, 1, 2, 0, 2, 1, 0, 1, 0, 2]
LABELS = ["石头　握紧拳头", "剪刀　食指中指张开", "布　伸开五指"]
PAGE = """<!doctype html><html lang=zh><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>猜拳 · 手势校准</title>
<style>*{box-sizing:border-box}body{background:#111720;color:#f8f7ee;margin:4vh auto;padding:0 20px;max-width:1040px;font:18px/1.6 system-ui,"Microsoft Yahei",sans-serif}header,footer{display:flex;align-items:center;justify-content:space-between}header{font-weight:700}span{font:16px monospace;color:#84dacb}h1{font-size:clamp(24px,4.4vw,48px);margin:10px 0;color:#ffe399}p{margin:8px 0 15px;color:#ccd5df}img{width:100%;display:block;border-radius:14px;background:black;aspect-ratio:8/3}button{background:#98f6d4;border:none;border-radius:10px;color:#11241d;padding:14px 28px;font-size:18px;font-weight:bold;cursor:pointer}button:disabled{opacity:.4}progress{width:100%;height:12px;accent-color:#98f6d4;margin:15px 0}#tip{flex:1;margin-right:12px}</style>
<header>猜拳训练场　/　单手校准<span id=hz></span></header><h1 id=cue>相机连接中</h1>
<p>开始时先移开手。看到「握拳准备」再把手放进画面，拳头正对镜头，手腕位置保持不动。两幅图里都要看全手指。</p>
<button type=button style="background:#2c415c;color:white;font-size:14px;padding:6px 15px;margin-bottom:10px" onclick="let p=document.getElementById('image');p.style.transform=p.style.transform?'':'scaleY(-1)'">上下翻转预览</button><img id=image alt="双目相机"><progress id=bar max=1 value=0></progress><footer><div id=tip></div><button id=go disabled>开始采样</button></footer>
<script>go.onclick=async()=>{go.disabled=true;await fetch('/start',{method:'POST'})};
async function tick(){try{let r=await(await fetch('/state',{cache:'no-store'})).json();hz.innerText=r.hz+' Hz';cue.innerText=r.cue;bar.value=r.ratio;tip.innerText=r.tip;go.disabled=!r.ready;if(!r.done)document.getElementById('image').src='/frame?'+Date.now();if(r.done)return}catch(e){cue.innerText='相机已停止';go.disabled=true}setTimeout(tick,80)}tick()</script></html>""".encode()


ENTRY = (
    PAGE.decode()
    .replace(
        "开始时先移开手。看到「握拳准备」再把手放进画面，拳头正对镜头，手腕位置保持不动。两幅图里都要看全手指。",
        "看到「移出画面」就把手完全移开，在画外摆好下一招。看到「入镜」再把手伸到中央，保持到下次提示。",
    )
    .replace("单手校准", "画外出拳校准")
    .replace(
        "cue.innerText=r.cue;",
        "cue.innerText=r.cue;cue.style.color=r.cue.startsWith('入镜')?'#91ffda':'#ffde94';",
    )
    .encode()
)


def entry_phase(t):
    if t < 2.5:
        return -1, -2, "请保持空场", "手在两幅画面外，等提示再入镜。"
    turn = int((t - 2.5) / 3.6)
    if turn >= len(ORDER):
        return -1, -4, "已完成，可以收手", "校准结束。"
    action = t - 2.5 - turn * 3.6
    label = ORDER[turn]
    ready = action < 1.6
    cue = ("移出画面　准备" if ready else "入镜　") + LABELS[label].split()[0]
    msg = "在画外准备好手势。" if ready else "保持手势，直到提示移出。"
    return turn, -1 if ready else label, cue, f"第 {turn + 1}/12 次　{msg}"


def phase(t):
    if t < 3.5:
        return -1, -2, "移出画面　采集空桌", "双手放到镜头之外，稍后按提示出拳。"
    turn = int((t - 3.5) / 2.6)
    if turn >= len(ORDER):
        return -1, -4, "已完成　可以收手", "样本已保存，可关闭页面。"
    action = t - 3.5 - turn * 2.6
    label = -1 if action < 1.0 else ORDER[turn]
    hint = f"第 {turn + 1} / {len(ORDER)} 次　手腕位置尽量不动，保持到下一次提示。"
    return turn, label, ("握拳准备" if label < 0 else LABELS[label]), hint


def collect(a):
    a.out.mkdir(parents=True, exist_ok=False)
    start = None
    done = False
    jpg = b""
    status = {}
    end = 2.5 + len(ORDER) * 3.6 if a.entry else 3.5 + len(ORDER) * 2.6

    class UI(http.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, b, mime):
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            if self.path == "/":
                return self.send(ENTRY if a.entry else PAGE, "text/html;charset=utf-8")
            if self.path.startswith("/frame?"):
                return self.send(jpg, "image/jpeg")
            if self.path == "/state":
                return self.send(json.dumps(status).encode(), "application/json")
            self.send_error(404)

        def do_POST(self):
            nonlocal start
            if self.path != "/start" or self.headers.get(
                "Origin"
            ) != "http://127.0.0.1:" + str(a.port):
                return self.send_error(403)
            if status.get("ready") and start is None:
                start = time.monotonic()
            self.send(b"ok", "text/plain")

    server = http.ThreadingHTTPServer(("127.0.0.1", a.port), UI)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    rows = []
    masks = []
    images = []
    first = last = 0
    count = 0
    with create_connection((a.host, 47128), timeout=15) as sock:
        while not (a.out / "stop").exists():
            if a.bhn:
                (seq, stamp, step, buf), mask = receive(sock, cnn=True)
            else:
                seq, stamp, step, buf = receive(sock)
                mask = np.zeros((60, 160), np.uint8)
            assert step == 2
            now = time.monotonic()
            if not first:
                first = now
            count += 1
            t = now - start if start is not None else -1
            if t < 0:
                cue, tip = (
                    "先试摆，再移开手按开始",
                    "约 46 秒，12 次画外出拳，仅保存在本机。"
                    if a.entry
                    else "约 35 秒，12 次出拳。只在本机保存本次校准。",
                )
            else:
                turn, label, cue, tip = entry_phase(t) if a.entry else phase(t)
                if label != -4:
                    rows.append((seq, stamp, t, turn, label))
                    masks.append(np.packbits(mask, bitorder="little"))
                    images.append(buf.view("<u2").reshape(240, 640)[::2, ::2].copy())
                else:
                    done = True
            if now - last > 0.066 or done:
                last = now
                bgr = cv2.cvtColor(buf, cv2.COLOR_BGR5652BGR)
                jpg = cv2.imencode(".jpg", bgr, [1, 88])[1].tobytes()
                status = {
                    "ready": start is None,
                    "done": done,
                    "ratio": max(0, min(t / end, 1)),
                    "cue": cue,
                    "tip": tip,
                    "hz": round((count - 1) / max(0.001, now - first), 1),
                }
            if done:
                break
    if done:
        np.savez(
            a.out / "take.npz",
            rows=rows,
            masks=masks,
            pixels=images,
            bhn=a.bhn,
            entry=a.entry,
        )
        print("SAVED", len(rows), flush=True)
        time.sleep(8)
    server.shutdown()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--entry", action="store_true")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--host", default="192.168.137.99")
    p.add_argument("--bhn", action="store_true")
    p.add_argument("--port", type=int, default=18768)
    collect(p.parse_args())
