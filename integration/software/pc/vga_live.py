"""Local dual-finger test page for vga60.joints.v1 UDP. PC Python 3.7+."""
import argparse
from collections import deque
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import sys
import threading
import time

from vga_monitor import JointStats, _Metric


NAMES = ('index', 'middle')
WEB = ('127.0.0.1', 18765)


def _filtered(doc):
    values = doc.get('filtered_degrees')
    if not isinstance(values, dict):
        return {}
    return {name: values[name] for name in doc['degrees']
            if type(values.get(name)) in (float, int) and 0 <= values[name] <= 180}


def _points(doc):
    """Send only real matched pixels from this exact packet to the browser."""
    result = [[], []]
    uv = doc.get('uv')
    if not isinstance(uv, dict):
        return result
    for name in doc['degrees']:
        eyes = uv.get(name)
        if not isinstance(eyes, (tuple, list)):
            continue
        colors = 'rgb' if name == 'index' else 'brg'
        for dst, rows in zip(result, eyes):
            if not isinstance(rows, (tuple, list)):
                continue
            for color, pt in zip(colors, rows):
                if (isinstance(pt, (tuple, list)) and len(pt) == 2
                        and all(type(x) in (int, float) for x in pt)
                        and 0 <= pt[0] < 640 and 0 <= pt[1] < 480):
                    dst.append([name, color, pt[0], pt[1]])
    return result


class _Window:
    """Count new source frames inside a fixed interval, including any silence."""
    def __init__(self, start, seconds):
        self.start, self.end = start, start+seconds
        self.arrivals = self.frames = 0
        self.both = _Metric(start)
        self.raw = {key: _Metric(start) for key in NAMES}
        self.filtered = {key: _Metric(start) for key in NAMES}

    def add(self, doc, now, fresh):
        if not self.start <= now < self.end:
            return
        self.arrivals += 1
        if not fresh:
            return
        self.frames += 1
        if len(doc['degrees']) == 2:
            self.both.record(now, False)
        for key, val in doc['degrees'].items():
            self.raw[key].record(now, False, val)
        for key, val in _filtered(doc).items():
            self.filtered[key].record(now, False, val)

    def report(self):
        duration = self.end-self.start
        return dict(seconds=duration, packets=self.arrivals, arrival_hz=self.arrivals/duration,
                    fresh=self.frames, fresh_hz=self.frames/duration,
                    complete=self.both.count, complete_hz=self.both.count/duration,
                    complete_max_gap_ms=self.both.gap_ms(self.end),
                    raw={key: m.summary(duration, self.end) for key, m in self.raw.items()},
                    filtered={key: m.summary(duration, self.end) for key, m in self.filtered.items()})


class LiveTest:
    def __init__(self, continuous=False):
        self.stats = JointStats('dual')
        self.history = deque(maxlen=16)
        self.recent = deque()
        self.locked = self.last = None
        self.doc = {}
        self.windows = {}
        self.continuous = continuous
        self.updated = threading.Condition()
        self.last_view = None

    def done(self, now):
        return self.locked is not None and now >= self.locked+18.

    def _expire(self, now):
        while self.recent and self.recent[0][0] <= now-1.:
            self.recent.popleft()
        if self.last is not None and now-self.last > .25:
            self.history.clear()

    def add(self, packet, now):
        if self.done(now):
            return None
        before = self.stats.fresh.count if self.stats.start is not None else 0
        doc = self.stats.add(packet, now)
        if doc is None:
            return None
        fresh = self.stats.fresh.count > before
        if fresh:
            self._expire(now)
            full = len(doc['degrees']) == 2
            self.recent.append((now, full))
            self.history.append(full)
            self.last, self.doc = now, doc
            if self.continuous:
                with self.updated:
                    self.updated.notify_all()
            elif self.locked is None and sum(self.history) >= 9:
                self.locked = now
                self.windows = dict(still=_Window(now+2., 6.), motion=_Window(now+8., 10.),
                                    total=_Window(now+2., 16.))
        for window in self.windows.values():
            window.add(doc, now, fresh)
        return doc

    def report(self, now):
        if not self.done(now):
            raise ValueError('Test incomplete')
        result = {key: window.report() for key, window in self.windows.items()}
        result.update(lock_elapsed_s=self.locked-self.stats.start,
                      stream=self.stats.report(self.locked+18.))
        return result

    def view(self, now):
        self._expire(now)
        elapsed = now-self.locked if self.locked is not None else -1.
        if self.continuous:
            phase, left = 'live', 0
        elif elapsed < 0:
            phase, left = 'wait', 0
        elif elapsed < 2:
            phase, left = 'ready', 2.-elapsed
        elif elapsed < 8:
            phase, left = 'still', 8.-elapsed
        elif elapsed < 18:
            phase, left = 'motion', 18.-elapsed
        else:
            phase, left = 'done', 0
        active = self.last is not None and now-self.last < .12 and phase != 'done'
        angles = dict(self.doc['degrees'], **_filtered(self.doc)) if active else {}
        return dict(phase=phase, remaining=left, elapsed=max(0., min(elapsed, 18.)),
                    source=self.doc.get('source_frame_id') if active else None,
                    locked_frames=sum(self.history), active=active, angles=angles,
                    complete_hz=sum(full for _, full in self.recent),
                    fresh_hz=len(self.recent), points=_points(self.doc) if active else [[], []],
                    result=self.report(now) if phase == 'done' else None)


PAGE = r"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>双指动捕实测 · VGA60</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#0b1620;color:#ebf4f9;font:16px/1.6 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:1060px;margin:auto;padding:clamp(14px,3vw,36px)}
header,.row{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
h1{font-size:1.18rem;margin:0}strong,#message{color:#70ebd2}#message{font-size:clamp(22px,3vw,32px);font-weight:650;margin-top:20px}
p{margin:10px 0}small,.dim{color:#aac1d2}progress{width:100%;height:12px;accent-color:#70ebd2}
#angles{font-size:1.35rem;font-variant-numeric:tabular-nums}section{display:grid;grid-template-columns:1fr 1fr;gap:12px}
canvas{display:block;width:100%;background:#102334;border:1px solid #2d4558;border-radius:10px}
figure{margin:0}figcaption{margin:4px 0;font-size:.9rem;color:#bfd3e3}
button{font:inherit;font-size:14px;color:#dbeaf4;background:#182e40;border:1px solid #46627b;border-radius:8px;padding:6px 14px;cursor:pointer}
[hidden]{display:none!important}
#result{white-space:pre-line;color:#d2ebff;font-variant-numeric:tabular-nums}
@media(max-width:540px){section{grid-template-columns:1fr}main{padding:12px}}
</style>
<main><header><h1>VGA60　双指动捕实测</h1><strong id="rate">等待板端数据</strong></header>
<div id="message">正在连接本机接收器</div><progress id="bar" value="0" max="18"></progress>
<div class="row"><p id="angles">食指 —　中指 —</p><span class="dim" id="note"></span></div>
<section>
<figure><figcaption>第一眼 · R</figcaption><canvas width="640" height="480" id="eye0"></canvas></figure>
<figure><figcaption>第二眼 · L</figcaption><canvas width="640" height="480" id="eye1"></canvas></figure>
</section>
<p id="result"></p>
<p>手背朝向镜头，食指、中指伸直并稍微分开。保持六枚贴纸在两眼视野内，避开边缘。</p>
<small>从指根到指尖，食指为红绿蓝，中指为蓝红绿。图中只画当前帧已匹配的贴纸，角度优先显示滤波值。<span id="hint">最近 16 帧中双指至少 9 帧有效时自动开始。</span></small>
<p><button id="stop" hidden>停止板端采集</button></p>
</main>
<script>
const el=id=>document.getElementById(id);
const colors={r:'#ff656d',g:'#67eab5',b:'#6aacff'};
function draw(id,pts){
 const c=el(id).getContext('2d'); c.clearRect(0,0,640,480);
 c.beginPath();c.strokeStyle='#20394b';c.lineWidth=1;
 for(let x=80;x<640;x+=80){c.moveTo(x,0);c.lineTo(x,480)}
 for(let y=80;y<480;y+=80){c.moveTo(0,y);c.lineTo(640,y)}
 c.stroke();
 for(const finger of ['index','middle']){
  const chain=pts.filter(pt=>pt[0]===finger);
  if(chain.length!==3)continue;
  c.beginPath();c.lineWidth=3;c.strokeStyle=finger==='index'?'#70ebd2':'#e9f5ff';
  chain.forEach(([,col,x,y],i)=>i?c.lineTo(x,y):c.moveTo(x,y));c.stroke();
 }
 for(const [name,col,x,y] of pts){
  c.beginPath();c.arc(x,y,8,0,Math.PI*2);c.fillStyle=colors[col];c.fill();
  c.strokeStyle='#e9f5ff';c.lineWidth=2;if(name==='middle')c.stroke();
 }
}
const labels={wait:'调整位置和光照，等待双指锁定',ready:'已锁定，伸直两指准备',still:'保持伸直，静止不动',motion:'缓慢弯曲、伸直两指，避免握拳',done:'测试完成，可以放下手了'};
const deg=x=>x==null?'—':x.toFixed(1)+'°';
function show(d){
 const r=d.result;
 if(d.phase==='live'){
  el('bar').hidden=true;
  el('hint').textContent='白边标记中指。缺测的手指会立即消失。';
  el('message').textContent=!d.active?'等待板端新帧':['等待双指进入视野','当前仅一指有效','双指跟踪中'][Object.keys(d.angles).length];
  el('stop').hidden=!d.can_stop;
 }else{
  el('message').textContent=labels[d.phase]+(d.remaining?'　'+Math.ceil(d.remaining)+' 秒':'');
 }
 el('bar').value=d.elapsed;
 el('rate').textContent=r?'双指平均有效 '+r.total.complete_hz.toFixed(1)+' Hz':'近一秒　新帧 '+d.fresh_hz+' Hz　双指有效 '+d.complete_hz+' Hz';
 el('angles').textContent='食指 '+deg(d.angles.index)+'　中指 '+deg(d.angles.middle);
 el('note').textContent=r?'静止 6 秒 · 运动 10 秒':!d.active?'暂无新测量':d.phase==='live'?'源帧 '+d.source:'近期双指有效 '+d.locked_frames+' / 16';
 d.points.forEach((pts,i)=>draw('eye'+i,pts));
 if(r){
  const jitter=k=>deg(r.still.raw[k].std_deg)+' / '+deg(r.still.filtered[k].std_deg);
  el('result').textContent='双指有效帧率　静止 '+r.still.complete_hz.toFixed(2)+' Hz　运动 '+r.motion.complete_hz.toFixed(2)+' Hz\n静止角度标准差（原始 / 滤波）　食指 '+jitter('index')+'　中指 '+jitter('middle')+'\n最长双指有效间隔 '+r.total.complete_max_gap_ms.toFixed(0)+' ms';
 }
}
let events=null,pending=null,painting=false,stopped=false;
function reset(message){
 pending=null;
 el('message').textContent=message;el('rate').textContent='—';el('angles').textContent='食指 —　中指 —';el('note').textContent='';
 draw('eye0',[]);draw('eye1',[]);
}
function subscribe(){
 events=new EventSource('/events');
 events.onmessage=e=>{
  if(stopped)return;
  pending=JSON.parse(e.data);
  if(painting)return;
  painting=true;requestAnimationFrame(()=>{painting=false;if(pending)show(pending);pending=null});
 };
 events.onerror=()=>{if(!stopped)reset('本机接收器未连接')};
}
el('stop').onclick=async()=>{
 el('stop').disabled=true;
 try{
  const response=await fetch('/stop',{method:'POST',headers:{'X-VGA-Control':'stop'}});
  if(!response.ok)throw Error();
  stopped=true;if(events)events.close();el('stop').hidden=true;
  reset('已请求板端停止采集');
 }catch(e){el('stop').disabled=false;el('note').textContent='停止请求未送达'}
};
async function read(){
 try{
  const d=await (await fetch('/status',{cache:'no-store',signal:AbortSignal.timeout(1000)})).json();
  show(d);if(d.result)return;
  if(d.phase==='live'){subscribe();return}
 }catch(e){
  reset('本机接收器未连接');
 }
 setTimeout(read,70);
}
read();
</script></html>""".encode('utf-8')


def web_server(session, lock, stop_event=None):
    class View(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def state(self):
            with lock:
                now = time.perf_counter()
                session.last_view = now
                state = session.view(now)
                state['can_stop'] = stop_event is not None
                stamp = session.last
            return stamp, json.dumps(state, allow_nan=False).encode()

        def do_POST(self):
            local = '%s:%d' % WEB
            if (stop_event is None or self.path != '/stop' or
                    self.headers.get('Host') != local or
                    self.headers.get('Origin') != 'http://'+local or
                    self.headers.get('X-VGA-Control') != 'stop'):
                self.send_error(403)
                return
            self.send_response(202)
            self.send_header('Content-Length', '0')
            self.end_headers()
            stop_event.set()

        def events(self):
            # One latest snapshot per source change, never queue stale samples.
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.connection.settimeout(2.)
            try:
                while not (stop_event and stop_event.is_set()):
                    stamp, data = self.state()
                    self.wfile.write(b'data: '+data+b'\n\n')
                    with session.updated:
                        session.updated.wait_for(lambda: session.last != stamp, .12)
            except OSError:
                pass

        def do_GET(self):
            if self.path == '/':
                data, mime = PAGE, 'text/html'
            elif self.path == '/events' and session.continuous:
                return self.events()
            elif self.path == '/status':
                _, data = self.state()
                mime = 'application/json'
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', mime+'; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(data)
    return ThreadingHTTPServer(WEB, View)


def run(sock, session, lock, sender=None, log=None):
    sock.settimeout(.1)
    while not session.done(time.perf_counter()):
        try:
            packet, addr = sock.recvfrom(65535)
        except socket.timeout:
            continue
        if sender and addr[0] != sender:
            continue
        now = time.perf_counter()
        with lock:
            doc = session.add(packet, now)
        if doc is None:
            continue
        sender = addr[0]
        if log:
            row = dict(doc, pc_elapsed_s=now-session.stats.start, sender_ip=sender)
            log.write(json.dumps(row, separators=(',', ':'))+'\n')
    return dict(session.report(time.perf_counter()), sender_ip=sender)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bind', default='0.0.0.0', help='Local IPv4 to receive UDP port 47001')
    p.add_argument('--sender', help='Optional board IPv4')
    p.add_argument('--jsonl', type=Path, help='New file for accepted packets and PC receipt times')
    p.add_argument('--report', type=Path, help='New JSON file for phase statistics')
    p.add_argument('--continuous', action='store_true', help='Live matched points until Ctrl+C')
    args = p.parse_args()
    if args.continuous and args.report:
        p.error('--report is only available with the timed test')
    session, lock = LiveTest(args.continuous), threading.Lock()
    server = None
    try:
        with ExitStack() as stack:
            sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            sock.bind((args.bind, 47001))
            server = web_server(session, lock)
            stack.callback(server.server_close)
            output = stack.enter_context(args.jsonl.open('x', encoding='utf-8')) if args.jsonl else None
            report = stack.enter_context(args.report.open('x', encoding='utf-8')) if args.report else None
            threading.Thread(target=server.serve_forever, daemon=True).start()
            stack.callback(server.shutdown)
            print('http://127.0.0.1:18765/   UDP 47001', file=sys.stderr, flush=True)
            result = run(sock, session, lock, args.sender, output)
            sock.close()
            if output:
                output.close()
            summary = json.dumps(result, indent=2)
            if report:
                report.write(summary+'\n')
                report.close()
            print(summary, flush=True)
            print('Finished. Ctrl+C closes the results page.', file=sys.stderr, flush=True)
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        p.error(str(exc))


if __name__ == '__main__':
    main()
