(() => {
document.title='三色板 · 六自由度';
el('depth').insertAdjacentHTML('beforebegin',`
<style>
#rig{display:flex;align-items:center;justify-content:center;flex-wrap:wrap;background:#0b151f;border-radius:16px;margin-bottom:12px}
#rig canvas{width:min(100%,520px)}
#read{min-width:300px;text-align:left;padding:14px;font:16px/1.9 monospace}
#read strong{color:#74e6bc}#read small{color:#adc4d6}#read button{font-size:15px;padding:6px 15px;margin:8px 6px 0 0}
#depth{font-size:17px}#xyz{font-size:14px}#view{max-height:37vh}
</style>
<section id="rig"><canvas width="1040" height="520"></canvas>
<div id="read"><strong id="quality">正在定位</strong>　<span id="hz"></span>
<div id="values"></div><small id="mode"></small><br>
<button id="zero" disabled>设为零位</button><button id="absolute">相机坐标</button>
</div></section>`);
const ctx=document.querySelector('canvas').getContext('2d');
ctx.scale(2,2);
const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0);
const mv=(r,v)=>r.map(row=>dot(row,v));
const add=(a,b)=>a.map((x,i)=>x+b[i]);
const sub=(a,b)=>a.map((x,i)=>x-b[i]);
const transpose=r=>r[0].map((_,i)=>r.map(row=>row[i]));
let ref=null, current=null, last=0, start=performance.now(), n=0, lost;
el('zero').onclick=()=>{if(current)ref=current};
el('absolute').onclick=()=>{ref=null};
function draw(sample){
 current=sample;
 el('zero').disabled=!sample;
 ctx.clearRect(0,0,520,260);
 el('mode').textContent=ref?'相对零位 · 相机轴':'左相机 · X 向右 / Y 向下 / Z 向前';
 el('quality').textContent=sample?'● 跟踪中':'○ 失锁 · 请检查三点';
 if(!sample){el('values').textContent='暂无有效位姿';return}
 const [t,r]=sample;
 const p=ref?sub(t,ref[0]):t;
 const a=ref?r.map(row=>mv(ref[1],row)):r;
 const [u,v,w]=a;
 const angles=[Math.atan2(w[1],w[2]),Math.atan2(-w[0],Math.hypot(w[1],w[2])),Math.atan2(v[0],u[0])];
 el('values').innerHTML=p.map((x,i)=>'XYZ'[i]+' '+x.toFixed(1)+' mm　 '+['Roll','Pitch','Yaw'][i]+' '+(angles[i]*180/Math.PI).toFixed(1)+'°').join('<br>');
 // Virtual perspective camera follows the initial centroid, with reduced translation gain.
 const origin=ref?ref[0]:anchor;
 const center=add([0,0,240],sub(t,origin).map(x=>x*.35));
 function project(x,y,z){
   const [X,Y,Z]=add(center,mv(r,[x,y,z]));
   return [260+420*X/Math.max(80,Z),130+420*Y/Math.max(80,Z)];
 }
 function path(points,fill,stroke){
   ctx.beginPath();points.forEach(q=>ctx.lineTo(...q));
   if(fill){ctx.closePath();ctx.fillStyle=fill;ctx.fill()}
   ctx.strokeStyle=stroke;ctx.stroke();
 }
 for(let i=0;i<520;i+=26)path([[i,0],[i,260]],null,'#1c2b39');
 for(let i=0;i<260;i+=26)path([[0,i],[520,i]],null,'#1c2b39');
 const face=z=>[[-46,-41],[46,-41],[46,61],[-46,61]].map(([x,y])=>project(x,y,z));
 const front=r[2][2]>=0?-3:3;
 const f=face(front),b=face(-front);
 path(b,'#446480','#83a2bf');
 f.forEach((q,i)=>path([q,f[(i+1)%4],b[(i+1)%4],b[i]],'#446480','#83a2bf'));
 path(f,'#ccdeed','#fff');
 const dots=[[-29.5,-23],[29.5,-23],[0,46]].map(([x,y])=>project(x,y,front));
 path(dots,null,'#7497ad');
 dots.forEach((q,i)=>{ctx.beginPath();ctx.arc(...q,7,0,7);ctx.fillStyle=['#ee314f','#21ab53','#245de8'][i];ctx.fill()});
 ctx.font='bold 14px sans-serif';
 [[54,0,0],[0,60,0],[0,0,60]].forEach((d,i)=>{
   const end=project(...d),color=['#b31e38','#007341','#224ec9'][i];
   ctx.lineWidth=2;path([project(0,0,0),end],null,color);ctx.lineWidth=1;
   ctx.fillStyle=color;ctx.fillText('XYZ'[i],...end);
 });
}
let anchor;
async function poll(){
 const ctrl=new AbortController(), timer=setTimeout(()=>ctrl.abort(),1800);
 try{
   const res=await fetch('/pose',{headers:{'X-Last-Frame':last},signal:ctrl.signal});
   if(!res.ok)throw Error();
   const [id,time,sample]=await res.json();
   last=id;
   if(sample&&!anchor)anchor=sample[0];
   draw(sample);
   clearTimeout(lost); lost=setTimeout(()=>{draw(null);el('hz').textContent=''},400);
   if(sample)n++;
   const now=performance.now();
   if(now-start>1500){el('hz').textContent=(1000*n/(now-start)).toFixed(1)+' Hz';start=now;n=0}
 }catch(e){draw(null);await new Promise(resolve=>setTimeout(resolve,500))}
 finally{clearTimeout(timer);poll()}
}
poll();
})();
