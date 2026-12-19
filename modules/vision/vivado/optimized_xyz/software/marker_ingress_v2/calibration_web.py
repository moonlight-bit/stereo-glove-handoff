"""Single-owner stereo preview for the directly connected PC."""
import io
import time
import cv2
from threading import Condition, Thread
from board_meter import BoardMeter
from sticker_meter import configure_stickers, hardware_points, triangulate, draw_points
import json
from socketserver import TCPServer, ThreadingMixIn
from threading import Lock
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image
from capture_stereo_preview import save_rgb565
from run_direct_board import DirectMarkerHardware, SLOTS
from rigid_pose import solve
from dual_track import DualTracker
from sticker_track import Tracker, rescue
from collections import Counter
import signal

PAGE = """<!doctype html><meta charset="utf-8"><title>双目测距</title>
<style>body{background:#13202a;color:white;font:18px sans-serif;max-width:1280px;margin:auto;text-align:center}
img{width:100%;max-height:73vh;object-fit:contain}button{background:#74e6bc;border:0;padding:12px 32px;border-radius:8px;font-size:18px}
header{display:flex;justify-content:space-around;padding:10px}p{margin:10px}</style>
<style>body{padding:12px}input{font:inherit;width:95px;padding:6px;border-radius:6px;border:0}
#depth{color:#74e6bc;font-size:28px}#delta{color:#ffd580}img{max-height:56vh}</style>
<p><a href="/markers" style="color:#74e6bc">三色贴纸</a> · <a href="/" style="color:white">棋盘格</a></p>
<b id="depth">正在取图</b><p id="xyz"></p>
<label>尺测深度 <input type="number" min="0" step="0.1" id="ruler"> cm</label>
<span id="delta"></span>
<header><span>左图</span><span id="fps">测速中</span><span>右图</span></header><img id="view">
<p id="hint">两边都拍全棋盘和白边，停稳后拍摄。保存完成再移动。</p>
<button id="snap" disabled>保存一对 · 空格</button> <span id="msg">正在连接…</span>
<script>
let busy=false, ready=false;
const v=document.querySelector('#view'), btn=document.querySelector('#snap'), m=document.querySelector('#msg');
const el=id=>document.getElementById(id);
const stickers=location.pathname==='/markers';
if(stickers){
 el('ruler').parentElement.hidden=true;
 el('hint').textContent='两眼都要看全三个圆点。坐标顺序为 X、Y、Z，单位 cm。';
}
let point=null;
function display(p){
 if(stickers){
  el('depth').textContent=p?'红绿 '+p.mm[0]+'　红蓝 '+p.mm[1]+'　绿蓝 '+p.mm[2]+' mm':'等待两眼匹配红、绿、蓝三个圆点';
  el('xyz').textContent=p?p.cm.map((row,i)=>'红绿蓝'[i]+' ('+row.join(', ')+')').join('　'):'';
  return;
 }
 point=p;
 el('depth').textContent=p?'棋盘中心深度 Z  '+p[2].toFixed(1)+' cm':'等待双眼识别完整棋盘格';
 el('xyz').textContent=p?'X '+p[0].toFixed(1)+'   Y '+p[1].toFixed(1)+'   光心到中心直线距离 '+Math.hypot(...p).toFixed(1)+' cm':'';
 const ref=Number(el('ruler').value);
 el('delta').textContent=p&&ref>0?'  误差（Z − 尺测） '+(p[2]-ref).toFixed(1)+' cm':'';
}
el('ruler').oninput=()=>display(point);
let timer, lastFrame='', started=performance.now(), count=0, refreshing=false;
async function refresh(){
 clearTimeout(timer);
 if(busy||refreshing)return;
 refreshing=true;
 const ctrl=new AbortController(), timeout=setTimeout(()=>ctrl.abort(),6000);
 try{
  const r=await fetch(stickers?'/preview?markers=1':'/preview?meter=1',{signal:ctrl.signal,headers:{'X-Last-Frame':lastFrame}});
  if(!r.ok)throw Error();
  const url=URL.createObjectURL(await r.blob());
  const old=v.src;
  v.src=url;
  URL.revokeObjectURL(old);
  await v.decode();
  lastFrame=r.headers.get('X-Frame')||'';
  count++;
  const now=performance.now();
  if(now-started>=1500){
   el('fps').textContent=(count*1000/(now-started)).toFixed(1)+' FPS';
   started=now;count=0;
  }
  if(!ready)m.textContent='预览中';
  ready=true;btn.disabled=busy;
  display(JSON.parse(r.headers.get('X-Point')));
 }catch(e){ready=false;btn.disabled=true;display(null);m.textContent='预览中断，正在重连'}
 finally{refreshing=false;clearTimeout(timeout);if(!busy)timer=setTimeout(refresh,ready?0:800)}
}
btn.onclick=async()=>{
 if(busy||!ready)return;
 busy=true;clearTimeout(timer);btn.disabled=true;m.textContent='正在拍摄和保存，请保持静止…';
 try{
 const r=await fetch('/save',{method:'POST',headers:{'X-Capture':'1'}});
 if(!r.ok)throw Error();
 m.textContent='已保存 '+await r.text();
 busy=false;refresh();
 }catch(e){m.textContent='保存状态未知，请核对目录后刷新'}
};
document.onkeydown=e=>{if(e.code==='Space'){e.preventDefault();if(!e.repeat)btn.click()}};
refresh();
</script>"""


def save_pair(pixels, token):
    index = max((int(p.name[5:]) for p in output.glob('pair_*')
                 if p.name[5:].isdigit()), default=0) + 1
    destination = output / ('pair_%03d' % index)
    with TemporaryDirectory(prefix='.capture_', dir=str(output)) as staging:
        pair = Path(staging) / 'pair'
        pair.mkdir()
        for eye, image in zip(('left', 'right'), np.hsplit(pixels, 2)):
            save_rgb565(pair / (eye + '.png'), image)
        metadata = dict(pair=index, frame_id=token['frame_id'],
                        timestamp_us=token['timestamp_us'])
        (pair / 'capture.json').write_text(json.dumps(metadata, indent=2) + '\n')
        pair.rename(destination)
    return destination.name


class PreviewServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    request_queue_size = 16

    def server_bind(self):
        TCPServer.server_bind(self)


save_lock = Lock()


class LatestFrame:
    def __init__(self):
        self.changed = Condition()
        self.until = self.markers_until = 0
        self.frame = self.error = None
        self.stopping = False
        self.total = self.valid = 0
        self.pose = self.dual = None
        self.dual_until = 0
        self.dual_tracker = DualTracker()
        self.dual_id = 0
        self.tracker = Tracker()
        self.burst = None
        self.burst_time = 0
        self.burst_left = 0
        self.burst_start = 0
        self.manual = False
        self.deadline = 0
        self.reasons = Counter()
        self.requested = False
        self.worker = Thread(target=self.run)
        self.worker.start()

    def close(self):
        with self.changed:
            self.stopping = True
            self.changed.notify_all()
        self.worker.join()

    def run(self):
        try:
            while True:
                with self.changed:
                    self.changed.wait_for(lambda: self.stopping or time.monotonic() < self.until)
                    if self.stopping:
                        return
                hardware.start_capture(SLOTS[0])
                while hardware.pending is not None:
                    token = hardware.acquire_pair()
                    acquired = time.monotonic()
                    try:
                        if not self.stopping and acquired < self.until:
                            next_slot = SLOTS[1] if token['base'] == SLOTS[0] else SLOTS[0]
                            hardware.start_capture(next_slot)
                        enabled = acquired < self.markers_until
                        dual = acquired < self.dual_until
                        if dual:
                            raw = []
                            for eye in ('R','L'):
                                regions,info = hardware.eye(token,eye)
                                raw.append((regions,info['errors']))
                        points,result,reason = self.tracker.read(hardware,token,meter,acquired,raw if dual else None) if enabled else (None,None,'off')
                        with self.changed:
                            requested = self.requested
                            self.requested = False
                        retry = (enabled and result is None and reason.startswith(("missing_","ambiguous_","stereo")) and
                                 self.tracker.last is not None and acquired-self.tracker.time < .24)
                        if (enabled or dual) and self.manual:
                            self.manual = False
                            self.burst = Path('glove_%d' % int(time.time()*1000))
                            self.burst.mkdir(exist_ok=False)
                            self.burst_left = 72
                            self.burst_start = acquired
                            self.burst_time = acquired + 2
                            self.deadline = acquired+60
                        take = False
                        if self.burst_left and acquired >= self.burst_time and acquired < self.deadline:
                            take = True
                        if take or requested or retry or reason=="hardware_4":
                            pixels = hardware.snapshot(token)
                    finally:
                        hardware.release_pair()
                    dual_data = self.dual_tracker.read(raw,meter,acquired) if dual else None
                    overflow = reason=="hardware_4"
                    if overflow or retry:
                        points,result,reason = rescue(pixels,meter,self.tracker,acquired,retry)
                    if take:
                        stem = self.burst / ('pair_%03d' % (72-self.burst_left))
                        pixels.tofile(str(stem)+'.raw')
                        stem.with_suffix('.json').write_text(json.dumps([acquired,reason,result,raw,dual_data] if dual else [acquired,reason,result,self.tracker.raw]))
                        self.burst_left -= 1
                        self.burst_time = acquired+.125
                    pose = solve(result) if result else None
                    with self.changed:
                        if dual:
                            self.dual_id += 1
                            self.dual = (self.dual_id,acquired,dual_data[0],dual_data[1])
                            self.changed.notify_all()
                        if enabled:
                            self.total += 1
                            self.valid += int(result is not None)
                            self.reasons[("overflow_" if overflow else "retry_" if retry else "")+reason] += 1
                            self.pose = (self.total, acquired, pose, result, reason, bool(retry or overflow))
                            self.changed.notify_all()
                        if requested:
                            self.frame = (token, pixels, acquired, enabled, points, result, dual_data)
                            self.changed.notify_all()
        except Exception as exc:
            with self.changed:
                self.error = exc
                self.changed.notify_all()
            raise

    def get(self, last=None, markers=False, fresh=False, dual=False):
        with self.changed:
            now = time.monotonic()
            self.until = now + 1
            if dual:
                self.dual_until = self.until
            if markers:
                self.markers_until = self.until
            self.changed.notify_all()

            def available():
                if self.error or self.stopping:
                    return True
                if self.frame is None:
                    self.requested = True
                    return False
                token, _, acquired, enabled, _, _, pair = self.frame
                match = (str(token['frame_id']) != last and (enabled or not markers) and (pair is not None or not dual)
                        and acquired >= (now if fresh else time.monotonic()-0.25))
                if not match:
                    self.requested = True
                return match

            if not self.changed.wait_for(available, 4) or self.error or self.stopping:
                return None
            return self.frame


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    disable_nagle_algorithm = True
    timeout = 10

    def log_request(self, code='-', size='-'):
        if code != 200:
            super().log_request(code, size)

    def reply(self, content, kind, point=None, frame_id=None):
        self.send_response(200)
        if frame_id is not None:
            self.send_header('X-Frame', frame_id)
            self.send_header('X-PL-Frames', str(frames.total))
            self.send_header('X-PL-Valid', str(frames.valid))
        self.send_header('X-Point', json.dumps(point))
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.path == '/burst':
            remaining = 72 if frames.manual else frames.burst_left
            return self.reply(json.dumps([remaining, bool(frames.burst), bool(remaining and not frames.manual and time.monotonic()>frames.deadline)]).encode(),'application/json')
        if self.path == '/tracking-stats':
            with frames.changed:
                counts = dict(frames.reasons)
            return self.reply(json.dumps(counts).encode(), 'application/json')
        if self.path == '/dual':
            last = self.headers.get('X-Last-Frame')
            with frames.changed:
                now = time.monotonic()
                frames.until = frames.dual_until = now+1
                frames.changed.notify_all()
                frames.changed.wait_for(lambda: frames.dual and frames.dual[1]>now-.15
                                        and str(frames.dual[0])!=last,1)
                sample = frames.dual
            if not sample or sample[1]<time.monotonic()-.2 or str(sample[0])==last:
                return self.send_error(503)
            return self.reply(json.dumps(sample).encode(),'application/json')
        if self.path in ('/pose','/tracking'):
            last = self.headers.get('X-Last-Frame')
            with frames.changed:
                now = time.monotonic()
                frames.until = frames.markers_until = now + 1
                frames.changed.notify_all()
                frames.changed.wait_for(lambda: frames.pose and frames.pose[1] > now-.15
                                        and str(frames.pose[0]) != last, 1)
                sample = frames.pose
            if not sample or sample[1] < time.monotonic()-.2:
                return self.send_error(503)
            return self.reply(json.dumps(sample if self.path=='/tracking' else sample[:3]).encode(), 'application/json')
        if self.path == '/pose.js':
            return self.reply(Path('pose.js').read_bytes(), 'application/javascript; charset=utf-8')
        if self.path in ('/', '/markers'):
            page = PAGE + ('<script src="/pose.js"></script>' if self.path == '/markers' else '')
            return self.reply(page.encode(), 'text/html; charset=utf-8')
        if not self.path.startswith('/preview?'):
            return self.send_error(404)
        markers = self.path == '/preview?markers=1'
        dual = self.path == '/preview?dual=1'
        item = frames.get(self.headers.get('X-Last-Frame'), markers,dual=dual)
        if item is None:
            return self.send_error(503)
        token, pixels, _, _, points, result, pair = item
        frame_id = str(token['frame_id'])
        if markers or dual:
            pixels = cv2.resize(pixels, (512,288), interpolation=cv2.INTER_NEAREST)
        rgb = cv2.cvtColor(pixels.view(np.uint8).reshape(*pixels.shape,2), cv2.COLOR_BGR5652RGB)
        point = None
        if dual:
            for finger,color in zip(pair[0],((93,255,207),(255,178,62))):
                if not finger:
                    continue
                for side,uv in enumerate(finger['uv']):
                    coords=np.rint(np.asarray(uv)*.4).astype(np.int32)
                    coords[:,0]+=256*side
                    cv2.polylines(rgb,[coords],False,color,1)
                    for x,y in coords:
                        cv2.circle(rgb,(int(x),int(y)),7,color,1)
        elif markers:
            point = result
            if point is not None:
                draw_points(rgb, [eye*0.4 for eye in points])
        elif self.path == '/preview?meter=1':
            point = meter.measure(rgb)
        frame = Image.fromarray(rgb if markers or dual else cv2.resize(rgb, (640,360), interpolation=cv2.INTER_AREA))
        buffer = io.BytesIO()
        frame.save(buffer, 'JPEG', quality=75)
        self.reply(buffer.getvalue(), 'image/jpeg', point, frame_id)

    def do_POST(self):
        if self.path == '/burst' and self.headers.get('X-Capture') == '1':
            import shutil
            with save_lock:
                if frames.manual or (frames.burst_left and time.monotonic()<frames.deadline):
                    return self.send_error(409)
                if shutil.disk_usage('.').free < 512*1024**2:
                    return self.send_error(507)
                frames.manual = True
            return self.reply(b'{}','application/json')
        if self.path != '/save' or self.headers.get('X-Capture') != '1':
            return self.send_error(403)
        with save_lock:
            item = frames.get(fresh=True)
            if item is None:
                return self.send_error(503)
            name = save_pair(item[1], item[0])
        self.reply(name.encode(), 'text/plain')


if __name__ == '__main__':
    output = Path('/home/xilinx/stereo_calibration_pairs')
    output.mkdir(exist_ok=True)
    config = Path('../compact_optimized_20261027/software/glove_color_thresholds.json')
    if not config.is_file():
        config = Path(__file__).resolve().parent.parent / 'glove_color_thresholds.json'
    meter = BoardMeter('stereo_38pairs_25mm.npz')
    server = PreviewServer(('192.168.137.99', 8765), Handler)
    hardware = DirectMarkerHardware(configure_stickers(json.loads(config.read_text())))
    cv2.setNumThreads(1)
    frames = LatestFrame()
    def stop_service(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop_service)
    signal.signal(signal.SIGINT, stop_service)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        frames.close()
        server.server_close()


