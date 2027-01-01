"""Local-only, low-rate skeleton preview and one timed real-time trial per launch."""

import http.server
import json
import threading
import time

import cv2

HTML = """<!doctype html><html lang=zh><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>双目裸手测试 · PianoMotion</title>
<style>
body{background:#0d1924;color:#eef7fb;font:17px/1.6 "Microsoft Yahei",sans-serif;max-width:1100px;padding:0 16px;margin:3vh auto}
b{color:#6be6bf}h2{font-size:23px;margin:0 0 15px}img{width:100%;border-radius:12px;display:block;background:#192f40;aspect-ratio:8/3}
main{padding:12px 0;color:#c9ddea}button{font:inherit;background:#6be6bf;border:0;padding:10px 24px;border-radius:8px;color:#0b2831;cursor:pointer}
button:disabled{opacity:.45}aside{display:flex;justify-content:space-around;color:#9fc4d7}#line{margin:12px 0;font-size:21px;color:#ffcf70}
footer{color:#97b4c9;font-size:14px;margin:14px 0}
</style>
<h2>PianoMotion　<b>裸手双目</b></h2>
<div id=stats>正在连接…</div>
<aside><span>R　第一视角</span><span>L　第二视角</span></aside>
<img id=pic alt="等待双目预览">
<main>两个画面是同一个场景。请把手和手腕同时放进两边的黄框里，指尖朝上。绿点通过三维检查，橙点仅有二维估计。可先测一只手。</main>
<div id=line></div><button id=go disabled>开始测量</button>
<footer>3 秒倒计时 · 5 秒静止 · 5 秒平移 · 6 秒轻触。预览约 9 Hz，处理速度按实际完成的双目帧对计算。这里只保存本机坐标和统计。</footer>
<script>
const el=id=>document.getElementById(id)
el('go').onclick=async()=>{el('go').disabled=true;await fetch('/go',{method:'POST'})}
async function update(){
try{
 const d=await (await fetch('/state',{cache:'no-store'})).json()
 el('stats').textContent='处理 '+d.hz+' 对/秒　 两眼检出 '+d.r+' / '+d.l+' 只手　 双目配对 '+d.n+' 只　 三维指尖 '+d.t+' 个'
 el('line').textContent=d.msg;el('go').disabled=!d.ready
 if(d.frame)el('pic').src='/frame?'+Date.now()
 if(d.done)return
}catch(e){el('line').textContent='预览已断开';el('go').disabled=true}
setTimeout(update,130)}
update()</script></html>""".encode()


class Viewer:
    def __init__(self, port):
        self.image = b""
        self.stats = {}
        self.begin = None
        self.msg = "等待采集"
        self.done = False
        self.last = 0
        self.lock = threading.Lock()
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, b, mime):
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(b)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    self.wfile.write(b)
                except OSError:
                    pass

            def do_GET(self):
                if self.path == "/":
                    return self.reply(HTML, "text/html; charset=utf-8")
                if self.path.startswith("/frame"):
                    return self.reply(owner.image, "image/jpeg")
                if self.path != "/state":
                    return self.send_error(404)
                state = dict(
                    owner.stats,
                    frame=bool(owner.image),
                    msg=owner.msg,
                    ready=owner.begin is None and bool(owner.image),
                    done=owner.done,
                )
                self.reply(json.dumps(state).encode(), "application/json")

            def do_POST(self):
                if (
                    self.path != "/go"
                    or self.headers.get("Origin") != f"http://127.0.0.1:{port}"
                ):
                    return self.send_error(403)
                with owner.lock:
                    if owner.begin is None and owner.image:
                        owner.begin = time.perf_counter() + 3
                self.reply(b"OK", "text/plain")

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        print(f"preview http://127.0.0.1:{port}/", flush=True)

    def update(self, rows, draw):
        now = rows[-1][2]
        if self.begin is not None and now >= self.begin + 16:
            return True
        if now - self.last < 0.11:
            return False
        self.last = now
        image = draw()
        for x1, x2 in ((20, 530), (750, 1260)):
            cv2.rectangle(image, (x1, 20), (x2, 460), (40, 208, 249), 2)
        self.image = cv2.imencode(".jpg", image, [1, 84])[1].tobytes()
        r = rows[-1]
        n = min(len(rows) - 1, 80)
        hz = round(n / (now - rows[-1 - n][2]), 1) if n else 0
        self.stats = {"hz": hz, "r": r[4], "l": r[5], "n": r[7], "t": r[9]}
        if self.begin is None:
            self.msg = "准备好后开始测量" if r[6] else "两幅画面都要能看到手"
        else:
            t = now - self.begin
            stages = [
                (0, "准备"),
                (5, "两手稍分开，静止"),
                (10, "缓慢平移"),
                (16, "轻抬落指，模拟弹琴"),
            ]
            stop, msg = next((s, m) for s, m in stages if t < s)
            self.msg = msg + "　" + str(int(stop - t + 0.999)) + " 秒"
        return False

    def finish(self, r):
        self.msg = (
            f"完成。处理 {r['hz']} 对/秒，至少一手配对 {r['paired1_hz']} 帧/秒，"
            f"双手配对 {r['paired2_hz']} 帧/秒，十指齐全 {r['full_tips_hz']} 帧/秒。可以收手。"
        )
        self.done = True
        time.sleep(4)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
