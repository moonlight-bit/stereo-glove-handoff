(()=>{
// Camera basis in mm: right, down, away. Digit order thumb to little.
const HandMath = (() => {
 const add=(a,b)=>a.map((x,i)=>x+b[i]), sub=(a,b)=>a.map((x,i)=>x-b[i]);
 const scale=(a,k)=>a.map(x=>x*k), dot=(a,b)=>a.reduce((s,x,i)=>s+x*b[i],0);
 const norm=a=>Math.hypot(...a), unit=a=>scale(a,1/norm(a));
 const mv=(r,v)=>r.map(row=>dot(row,v)), relative=(a,b)=>a.map(row=>mv(b,row));
 const clamp=(v,min=0,max=1)=>Math.min(max,Math.max(min,v));
 const rad=Math.PI/180, {sin,cos}=Math;
 const eye=[[1,0,0],[0,1,0],[0,0,1]];
 function quat(m){
   const [[a,b,c],[d,e,f],[g,h,i]]=m;
   const rows=[[1+a+e+i,h-f,c-g,d-b],[h-f,1+a-e-i,b+d,c+g],
     [c-g,b+d,1-a+e-i,f+h],[d-b,c+g,f+h,1-a-e+i]];
   return unit(rows.reduce((x,y)=>dot(x,x)>dot(y,y)?x:y));
 }
 function matrix([w,x,y,z]){
   return [[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],
    [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],
    [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]];
 }
 function smooth(prev,raw,dt){
   if(!prev||dt<=0||dt>.25)return raw;
   const [p,r]=prev,[t,m]=raw,q=quat(r),u=quat(m),k=dot(q,u);
   // Shortest-arc normalized quaternion interpolation, faster response in motion.
   const gain=v=>1-Math.exp(-dt*(5+48*clamp(v)));
   const alpha=gain(Math.max(0,2*Math.acos(clamp(Math.abs(k)))/dt-.55)/2);
   return [add(p,scale(sub(t,p),gain(Math.max(0,norm(sub(t,p))/dt-14)/100))),
     matrix(unit(add(scale(q,1-alpha),scale(u,k<0?-alpha:alpha))))];
 }
 function joint(p){
   if(!p||p.length!==3||!p.flat().every(Number.isFinite))return null;
   const a=sub(p[1],p[0]),b=sub(p[2],p[1]);
   if(Math.min(norm(a),norm(b))<8)return null;
   return Math.acos(clamp(dot(unit(a),unit(b)),-1,1))/rad;
 }
 const sizes=[[35,29,23],[43,25,18],[47,29,19],[44,27,18],[35,21,16]];
 const bases=[[-29,25,4],[-30,-33,0],[-10,-38,0],[10,-34,1],[29,-25,3]];
 function fk(bends,angle=null,middle=null){
   const points=[[0,46,0]];
   for(let i=0;i<5;i++){
     const b=clamp(bends[i]), side=[-48,-10,-2,7,17][i]*(1-.77*b)*rad;
     let p=bases[i],pitch=0;
     points.push(p);
     for(let j=0;j<3;j++){
       if(i===0){
         // Thumb opposition sweeps across the palm and lifts off its surface.
         const s=(-48+23*j+b*(73+20*j))*rad;
         pitch=(10+38*b-14*j*b+18*sin(Math.PI*clamp(b/.56)))*rad;
         p=add(p,scale([sin(s)*cos(pitch),-cos(s)*cos(pitch),sin(pitch)],sizes[i][j]));
       }else{
         const measured=i===1?angle:i===2?middle:null;
         pitch+=rad*(measured!==null?(j===1?measured:0):[76,98,58][j]*b);
         p=add(p,scale([sin(side)*cos(pitch),-cos(side)*cos(pitch),sin(pitch)],sizes[i][j]));
       }
       points.push(p);
     }
   }
   return points;
 }
 return {add,sub,scale,dot,norm,mv,relative,clamp,rad,eye,quat,matrix,smooth,joint,sizes,fk};
})();
if(typeof module!=='undefined')module.exports=HandMath;


// Depth-sorted, perspective-projected mechanical hand. No CDN or GPU required.
function drawHand(canvas,points,rotation,translation,wire,tracked=null){
 const {add,sub,scale,mv}=HandMath, ctx=canvas.getContext('2d');
 const w=canvas.width,h=canvas.height,k=Math.min(w/310,h/266);
 ctx.setTransform(k,0,0,k,w/2,h*.57);
 ctx.clearRect(-w/k,-h/k,2*w/k,2*h/k);
 const world=p=>add(mv(rotation,p),scale(translation,.42));
 const project=([x,y,z])=>[x*460/Math.max(120,460+z),y*460/Math.max(120,460+z)];
 const queue=[];
 function poly(pts,fill,stroke='#233f50'){
   ctx.beginPath();pts.forEach(p=>ctx.lineTo(...p));ctx.closePath();
   ctx.fillStyle=fill;ctx.fill();ctx.lineWidth=.55;ctx.strokeStyle=stroke;ctx.stroke();
 }
 function circle([x,y],r,fill){
   ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);ctx.fillStyle=fill;ctx.fill();
 }
 function face(vertices,color){
   const v=vertices.map(world);
   queue.push([v.reduce((a,p)=>a+p[2],0)/v.length,()=>poly(v.map(project),color)]);
 }
 if(!wire){
   const palm=[[-37,-32],[-11,-40],[14,-36],[35,-26],[39,-8],[32,25],[22,45],[-22,45],[-39,19]];
   const edge=(i,z)=>[...palm[i],z];
   for(let i=0;i<palm.length;i++){
     const j=(i+1)%palm.length;
     face([edge(i,-8),edge(j,-8),edge(j,8),edge(i,8)],i%2?'#637e91':'#92a9b8');
   }
   for(const z of [-8,8]){
     face(palm.map((_,i)=>edge(i,z)),z<0?'#bed1dc':'#889fae');
     face([[-25,-17,z*1.05],[23,-16,z*1.05],[26,5,z*1.05],[13,29,z*1.05],[-13,29,z*1.05],[-27,3,z*1.05]],'#244250');
     face([[-14,-8,z*1.1],[14,-8,z*1.1],[10,-3,z*1.1],[-10,-3,z*1.1]],'#62f2cc');
     face([[-21,37,z*1.12],[21,37,z*1.12],[19,55,z*1.12],[-19,55,z*1.12]],'#517487');
   }
 }
 const nodes=points.map(world);
 nodes.forEach((p,i)=>{
   const digit=Math.floor((i-1)/4),j=(i-1)%4;
   if(tracked&&(digit===1||digit===2)&&tracked[digit-1]===null)return;
   const radius=wire?2.4:(!i?7:[8,7.6,8,7.4,6.6][digit]-j*.7);
   const s=project(p),r=radius*460/Math.max(120,460+p[2]);
   if(i&&(j||wire)){
     const a=nodes[j?i-1:0],q=project(a);
     queue.push([(p[2]+a[2])/2,()=>{
       const dx=s[0]-q[0],dy=s[1]-q[1],length=Math.hypot(dx,dy);
       if(length<.1)return;
       ctx.save();ctx.translate(...q);ctx.rotate(Math.atan2(dy,dx));
       const g=ctx.createLinearGradient(0,-r,0,r);
       ['#7996a8','#f3fbff','#c2d4e0','#7390a2'].forEach((c,n)=>g.addColorStop(n/3,c));
       ctx.lineCap='round';ctx.lineWidth=wire?1.3:r*1.85;ctx.strokeStyle=wire?'#83cffa':g;
       ctx.beginPath();ctx.moveTo(0,0);ctx.lineTo(length,0);ctx.stroke();
       if(!wire&&length>r*2){
         ctx.fillStyle='#557889';ctx.fillRect(length*.32,-r*.47,length*.36,r*.94);
         ctx.fillStyle='#a4fce3';ctx.fillRect(length*.35,-r*.1,length*.25,r*.2);
       }
       ctx.restore();
     }]);
   }
   queue.push([p[2]-radius,()=>{
     circle(s,r,'#163341');circle(s,r*.76,j===3?'#5aeac4':'#89a9bb');
     circle(s,r*.43,j===3?'#caffef':'#294c5d');
   }]);
 });
 queue.sort((a,b)=>b[0]-a[0]).forEach(([,paint])=>paint());
}

// Board coordinates are cm. Segment lengths (mm) only reject implausible observations.
const JointFilter=(()=>{
 const math=typeof module!=='undefined'?require('./hand_math.js'):HandMath;
 function median(xs){
   const a=xs.slice().sort((a,b)=>a-b),i=Math.floor(a.length/2);
   return (a[i]+a[a.length-1-i])/2;
 }
 function measure(cm){
   if(!Array.isArray(cm)||cm.length!==3||
      !cm.every(p=>Array.isArray(p)&&p.length===3&&p.every(Number.isFinite)&&p[2]>0))return null;
   const p=cm.map(q=>math.scale(q,10)),raw=math.joint(p);
   if(!Number.isFinite(raw))return null;
   return {raw,lengths:[math.norm(math.sub(p[1],p[0])),math.norm(math.sub(p[2],p[1]))]};
 }
 function fit(rows){
   const samples=rows.filter(s=>s&&s.raw<18&&s.lengths.every(x=>x>=8&&x<=45));
   if(samples.length<15)return null;
   const lengths=[0,1].map(i=>median(samples.map(s=>s.lengths[i])));
   const zero=median(samples.map(s=>s.raw));
   const stable=samples.filter(s=>Math.abs(s.raw-zero)<=5&&
     lengths.every((x,i)=>Math.abs(x-s.lengths[i])<Math.max(2,x*.12)));
   if(stable.length<15||zero>12)return null;
   return {lengths,zero};
 }
 class Filter{
   constructor(profile=null){
     this.profile=profile;
     this.lengths=profile?.lengths||[20.3,16.8];
     this.zero=profile?.zero||0;
     this.time=-Infinity;this.value=null;
   }
   read(sample,time){
     if(!sample||!Number.isFinite(time)||time<=this.time)return null;
     if(!sample.lengths.every((x,i)=>Math.abs(x-this.lengths[i])<=Math.max(4,this.lengths[i]*.25)))return null;
     const target=Math.max(0,sample.raw-this.zero);
     const dt=time-this.time;
     if(dt>.28)this.value=target;
     else{
       // Follow large changes quickly, damp small jitter independently of sample rate.
       const speed=6+34*Math.min(1,Math.abs(target-this.value)/14);
       this.value+=(target-this.value)*(1-Math.exp(-dt*speed));
     }
     this.time=time;
     return this.value;
   }
 }
 return {measure,fit,Filter};
})();
if(typeof module!=='undefined')module.exports=JointFilter;

async function handApp(){
 busy=true;clearTimeout(timer);document.onkeydown=null;
 document.title='双目手部实验台';
 const {eye,rad,relative,sub,mv,smooth,fk,clamp}=HandMath;
 const root=document.createElement('main');
 document.body.append(root);
 root.innerHTML=`
 <style>
 body{max-width:1170px;background:#09131d;color:#e5f0f7;font:15px system-ui;text-align:left;padding:22px}
 body>:not(main){display:none!important}main *{box-sizing:border-box}
 main nav,main .row{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
 main nav{margin-bottom:20px}main b{font-size:21px}main a,main small{color:#99b1c5;text-decoration:none}
 main button{font:inherit;cursor:pointer;color:#c9dce8;background:#1d3546;border:1px solid #2a4557;padding:8px 14px}
 main button:hover{border-color:#72e8cc}main button.on{background:#73ebcb;color:#093231}
 main button:disabled{opacity:.4;cursor:default}
 #layout{display:grid;grid-template-columns:1.9fr 1fr;gap:16px;margin:15px 0}
 main article,main aside{background:#101f2c;border:1px solid #24394b;border-radius:16px;padding:19px}
 main article{background:radial-gradient(ellipse at center,#1e3949,transparent 73%),linear-gradient(#20334355 1px,transparent 1px),linear-gradient(90deg,#20334355 1px,transparent 1px),#0d1b27;background-size:auto,32px 32px,32px 32px,auto}
 main canvas{display:block;width:100%}#handScene{height:clamp(330px,52vh,610px);touch-action:none;cursor:grab}
 main em{font:15px monospace;color:#73ebcb}main h3{font-size:15px;margin:0 0 14px}
 main label{display:grid;grid-template-columns:52px minmax(60px,1fr) 48px;align-items:center;gap:9px;margin:16px 0;color:#abc2d4}
 main input[type=range]{width:100%;accent-color:#73ebcb}main output{text-align:right;font:15px monospace}
 main hr{margin:21px 0;border:0;border-top:1px solid #2b4050}
 #coords{display:grid;grid-template-columns:repeat(3,1fr);gap:9px;margin:15px 0}
 #coords div{padding:10px;background:#0a1722;border-radius:8px}#coords span{display:block;font:18px monospace;margin-top:7px}
 #note{color:#aec6d8;line-height:1.75;min-height:49px}#trace{height:65px;margin-top:10px}
 #jointFeed{width:100%;max-height:225px}#jointFeed[hidden]{display:none}
 @media(max-width:810px){#layout{grid-template-columns:1fr}body{padding:10px}main button{padding:8px}}
 </style>
 <nav><b>双目手部实验台　<em>21 POINTS</em></b><a href="/markers">返回三色板 ↗</a></nav>
 <div class="row"><div id="modes"><button>视觉跟随</button> <button>手动调节</button> <button>动作演示</button> <button>单关节</button> <button>双指</button></div><em id="source"></em></div>
 <div id="layout"><article><div class="row"><strong id="state"></strong><small id="rate"></small></div>
 <canvas id="handScene"></canvas><div class="row"><button id="zeroHand">设为零位</button><button id="skeleton">骨架视图</button><button id="side">掌侧</button><button id="resetView">重置视角</button></div>
 </article><aside><div class="row"><strong id="heading"></strong><small>拖动模型转动视角</small></div>
 <div id="coords"></div><div id="note"></div><img hidden id="jointFeed"><div hidden id="burstBox"><button id="burst">录制 72 对原图</button> <small id="progress"></small></div><hr>
 <div class="row"><strong>手指屈曲</strong><small id="kind"></small></div>
 <div id="fingers"></div><div class="row" id="presets"><button>张开</button><button>握拳</button><button>指向</button><button>捏合</button></div>
 </aside></div>
 <aside><div class="row"><strong id="series"></strong><em id="reading"></em></div><canvas id="trace" width="1000" height="90"></canvas></aside>`;
 const $=id=>root.querySelector('#'+id), scene=$('handScene');
 $('burst').onclick=async()=>{
   $('burst').disabled=true;
   try{
     const res=await fetch('/burst',{method:'POST',headers:{'X-Capture':'1'}});
     if(!res.ok&&res.status!==409)throw Error();
     $('progress').textContent='2 秒后开始，请保持页面打开';
   }catch(e){$('progress').textContent='无法启动，请检查板端服务';$('burst').disabled=false}
 };
 async function progress(){
   try{
     if(mode===3){
       const [left,started,expired]=await (await fetch('/burst')).json();
       $('burst').disabled=!!left&&!expired;
       $('progress').textContent=expired?'采集超时':left?'已保存 '+(72-left)+' / 72':started?'已完成 72 / 72':'2 秒后开始';
     }
   }catch(e){}finally{setTimeout(progress,650)}
 }
 const modes=[...$('modes').children],names=['拇指','食指','中指','无名指','小指'];
 $('fingers').innerHTML=names.map(n=>'<label>'+n+'<input type="range" min="0" max="100" value="0"><output></output></label>').join('');
 const inputs=[...root.querySelectorAll('input')];
 const bends=[0,0,0,0,0], presets=[[0,0,0,0,0],[.9,1,1,1,1],[.65,0,1,1,1],[.27,.64,.28,.35,.42]];
 inputs.forEach((s,i)=>s.oninput=()=>bends[i]=s.value/100);
 [...$('presets').children].forEach((b,i)=>b.onclick=()=>bends.splice(0,5,...presets[i]));
 let mode=0,wire=false,ref,filtered,angle=null,lastTime=0,epoch=0,seen=0,seq='',yaw=0,pitch=0;
 let started=0,count=0,stamp=0,history=[],lastPlot=0,request;
 let holding=false,reason='等待双眼识别三个标记';
 let rot=eye,pos=[0,0,0],visible=false;
 function center(){ref=filtered;rot=eye;pos=[0,0,0];history=[]}
 let filter=new JointFilter.Filter(),cal=null,calStart=0;
 const report=$('note');
 let dualFilters=[new JointFilter.Filter(),new JointFilter.Filter()],dualAngles=[null,null];
 function resetDual(){
   dualAngles=[null,null];dualFilters=dualFilters.map(f=>new JointFilter.Filter(f.profile));
 }
 function dualNote(){
   return (dualFilters.every(f=>f.profile)?'双指已校准':'双指伸直并稍分开，点击双指校准')+' · 从指根到指尖，食指红绿蓝，中指蓝红绿。';
 }
 function dualUpdate(data){
   const [id,time,pair,status]=data;seq=id;
   if(dualFilters.some(f=>time<f.time))resetDual();
   const samples=pair.map(p=>JointFilter.measure(p?.cm));
   if(cal&&samples.every(Boolean)){
     cal.push(samples);report.textContent='双指保持伸直 · '+cal.length+' / 20';
     if(cal.length===20){
       const profiles=[0,1].map(i=>JointFilter.fit(cal.map(row=>row[i])));
       cal=null;
       if(profiles.every(Boolean)){dualFilters=profiles.map(p=>new JointFilter.Filter(p));history=[]}
       report.textContent=(profiles.every(Boolean)?'成功 · ':'校准失败，保留原值 · ')+dualNote();
     }
   }
   const next=dualFilters.map((f,i)=>f.read(samples[i],time));
   if(next.every(x=>x===null))return missed(status==='both'?'length':status);
   dualAngles=next;angle=next[0];
   next.forEach((v,i)=>bends[i+1]=v===null?0:clamp(v/110));
   $('coords').innerHTML=next.map((v,i)=>'<div><small style="color:'+(i?'#ffb23e':'#5dffcf')+'">'+(i?'中指':'食指')+'</small><span>'+(v===null?'失锁':v.toFixed(1)+'°')+'</span></div>').join('');
   holding=false;visible=true;seen=performance.now();
   if(next.every(v=>v!==null))count++;
   if(seen-started>=1500){$('rate').textContent='双指 '+(1000*count/(seen-started)).toFixed(1)+' Hz';count=0;started=seen}
 }
 function describe(){return (filter.profile?'伸直零位 '+filter.zero.toFixed(1)+'°':'未校准，请伸直食指后点击「伸直校准」')+' · 模型上限 110°。'}
 $('zeroHand').onclick=()=>{
   if(mode<3)return center();
   cal=[];calStart=performance.now();report.textContent='保持伸直 · 等待有效三点';
   $('zeroHand').disabled=true;
 };
 $('skeleton').onclick=()=>{wire=!wire;$('skeleton').textContent=wire?'实体视图':'骨架视图'};
 $('side').onclick=()=>{yaw=2.38;pitch=-.18};
 $('resetView').onclick=()=>{yaw=pitch=0};
 scene.onpointerdown=e=>scene.setPointerCapture(e.pointerId);
 scene.onpointermove=e=>{if(scene.hasPointerCapture(e.pointerId)){yaw+=e.movementX*.01;pitch=clamp(pitch-e.movementY*.01,-1.55,1.55)}};
 function switchTo(i){
   mode=i;resetDual();cal=null;holding=false;reason='等待定位';epoch++;request?.abort();ref=filtered=null;seq='';seen=count=lastTime=0;angle=null;history=[];
   visible=i===1||i===2;started=performance.now();rot=eye;pos=[0,0,0];yaw=i===0?0:i>=3?-1.05:2.38;pitch=i===0?0:-.18;
   modes.forEach((b,j)=>b.classList.toggle('on',i===j));
   $('source').textContent=['相机位姿 + 模拟手指','本地模拟','本地模拟','三点空间夹角','双指 · 六点匹配'][i];
   $('heading').textContent=['相对零位','手动控制','自动循环','食指近侧指间关节','双指近侧指间关节'][i];
   $('kind').textContent=['滑块模拟','滑块模拟','演示数据','食指角度估算','食指和中指'][i];
   $('note').textContent=['首帧自动定零。位移单位 mm，角度单位 °。X 向右、Y 向下、Z 向前。','滑块分别控制五指，拖动模型可从侧面观察关节。','演示张手、握拳、指向和捏合。此模式不读取相机。','红贴近指根，绿贴中间关节，蓝贴远端。保持三点可见，伸直为 0°，模型最大弯曲 110°。'][i];
   $('series').textContent=['前后位移 · mm','食指屈曲 · %','食指屈曲 · %','校正弯曲角 · °','食指（青） / 中指（橙） · °'][i];
   $('rate').textContent='';$('coords').innerHTML='';$('jointFeed').hidden=i<3;$('burstBox').hidden=i<3;
   $('zeroHand').textContent=i===4?'双指校准':i===3?'伸直校准':'设为零位';
   $('zeroHand').disabled=i<3;
   if(i===4)report.textContent=dualNote();
   if(i===3)report.textContent=describe();
   inputs.forEach((s,j)=>{s.disabled=i>=2;bends[j]=0});
   $('presets').style.display=i>=2?'none':'flex';
 }
 modes.forEach((b,i)=>b.onclick=()=>switchTo(i));switchTo(new URLSearchParams(location.hash.split('?')[1]).has('dual')?4:0);
 function missed(code){
   const [what,side,color]=code.split('_'),cn={red:'红',green:'绿',blue:'蓝'};
   reason=what==='missing'?(side==='0'?'左图':'右图')+'缺少'+cn[color]+'点':
     what==='ambiguous'?cn[side]+'点匹配不确定':
     ({ok:'三点不符合纸板尺寸 · 手指请选单关节',length:'指段长度异常',geometry:'点间距异常',stereo:'双目匹配失败',network:'连接中断'})[code]||'等待三个标记';
   if(mode===4)reason=({waiting:'等待六点同时可见',ambiguous:'两指配对不确定',network:'连接中断',hardware:'本帧识别异常'})[code]||'指段长度异常';
   if(visible&&performance.now()-seen<180){holding=true;$('zeroHand').disabled=true;return}
   lost();
 }
 async function preview(){
   const gen=epoch;
   try{
     if(mode>=3){
       const res=await fetch(mode===4?'/preview?dual=1':'/preview?markers=1',{signal:AbortSignal.timeout(1600)});
       if(res.ok){
         const blob=await res.blob();
         if(gen===epoch){const img=$('jointFeed');URL.revokeObjectURL(img.src);img.src=URL.createObjectURL(blob)}
       }
     }
   }catch(e){}finally{setTimeout(preview,180)}
 }
 function lost(){
   holding=false;
   visible=false;filtered=null;angle=null;if(mode===4){dualAngles=[null,null];bends[1]=bends[2]=0}if(mode===3)bends[1]=0;$('zeroHand').disabled=true;
   $('coords').innerHTML='';$('rate').textContent='';count=0;started=performance.now();
 }
 async function poll(){
   const generation=epoch, single=mode===3;
   if(mode!==0&&!single&&mode!==4)return setTimeout(poll,100);
   request=new AbortController();
   const timeout=setTimeout(()=>request.abort(),1700);
   let delay=0;
   try{
     const res=await fetch(mode===4?'/dual':'/tracking',{signal:request.signal,headers:{'X-Last-Frame':seq}});
     if(!res.ok)throw Error();
     const data=await res.json();
     if(epoch!==generation)return;
     if(mode===4)return dualUpdate(data);
     if(single){
       if(data[1]<filter.time)filter=new JointFilter.Filter(filter.profile);
       seq=data[0];
       const sample=JointFilter.measure(data[3]?.cm);
       if(cal&&sample){
         cal.push(sample);report.textContent='保持伸直 · '+cal.length+' / 20';
         if(cal.length===20){
           const profile=JointFilter.fit(cal);cal=null;
           if(profile){filter=new JointFilter.Filter(profile);history=[]}
           report.textContent=(profile?'校准成功 · ':'校准失败，保留原值 · ')+describe();
         }
       }
       if(!sample)return missed(data[3]?'geometry':data[4]);
       const next=filter.read(sample,data[1]);
       if(next===null)return missed('length');
       angle=next;
       bends[1]=clamp(angle/110);
       $('coords').innerHTML=[['原始夹角',sample.raw.toFixed(1)+'°'],['弯曲角',angle.toFixed(1)+'°'],['来源',data[5]?'补检':'直接']]
          .map(([label,v])=>'<div><small>'+label+'</small><span>'+v+'</span></div>').join('');
     }else{
       const [id,time,sample]=data;seq=id;
       if(!sample)return missed(data[4]);
       filtered=smooth(filtered,sample,time-lastTime);lastTime=time;
       if(!ref)center();
       rot=relative(filtered[1],ref[1]);pos=sub(filtered[0],ref[0]);
       $('zeroHand').disabled=false;
       const [a,b,c]=rot;
       const nums=pos.concat([Math.atan2(c[1],c[2]),Math.atan2(-c[0],Math.hypot(c[1],c[2])),Math.atan2(b[0],a[0])].map(x=>x/rad));
       $('coords').innerHTML=nums.map((x,i)=>'<div><small>'+['X','Y','Z','Roll','Pitch','Yaw'][i]+'</small><span>'+x.toFixed(1)+'</span></div>').join('');
     }
     holding=false;visible=true;seen=performance.now();count++;
     if(seen-started>=1500){$('rate').textContent=(1000*count/(seen-started)).toFixed(1)+' Hz';count=0;started=seen}
   }catch(e){if(epoch===generation){missed('network');delay=400}}
   finally{clearTimeout(timeout);setTimeout(poll,delay)}
 }
 function animate(now){
   requestAnimationFrame(animate);
   if(now-stamp<30)return;stamp=now;
   if((mode===0||mode>=3)&&visible&&now-seen>(holding?180:350)){if(!holding)reason='等待新数据';lost()}
   if(mode>=3){
     if(cal&&now-calStart>9000){cal=null;report.textContent='校准超时，保留原值 · '+(mode===4?dualNote():describe())}
     $('zeroHand').disabled=!!cal;
   }
   if(mode===2){
     const t=(now-started)/2100,i=Math.floor(t)%presets.length,s=(1-Math.cos(Math.PI*(t%1)))/2;
     bends.forEach((_,j)=>bends[j]=presets[i][j]*(1-s)+presets[(i+1)%presets.length][j]*s);
   }
   inputs.forEach((s,i)=>{s.value=Math.round(bends[i]*100);s.nextSibling.textContent=mode===4?(dualAngles[i-1]!=null?dualAngles[i-1].toFixed(0)+'°':'—'):mode===3?(i===1&&visible?angle.toFixed(0)+'°':'—'):s.value+'%'});
   $('state').textContent=holding?'短暂保持 · '+reason:visible?(mode===4?(dualAngles.includes(null)?'部分跟踪 · 失锁指已隐藏':'● 双指跟踪中'):mode===0||mode===3?'● 跟踪中':'● 模拟中'):reason;
   const w=Math.round(scene.clientWidth*1.5),h=Math.round(scene.clientHeight*1.5);
   if(scene.width!==w||scene.height!==h){scene.width=w;scene.height=h}
   const {sin,cos}=Math;
   const view=[[cos(yaw),0,sin(yaw)],[sin(pitch)*sin(yaw),cos(pitch),-sin(pitch)*cos(yaw)],[-cos(pitch)*sin(yaw),sin(pitch),cos(pitch)*cos(yaw)]];
   const points=fk(bends,angle===null?null:Math.min(angle,110),mode===4&&dualAngles[1]!=null?Math.min(dualAngles[1],110):null);
   if(visible)drawHand(scene,points.map(p=>mv(view,mv(rot,p))),eye,pos,wire,mode===4?dualAngles:null);
   else{const ctx=scene.getContext('2d');ctx.resetTransform();ctx.clearRect(0,0,w,h)}
   if(now-lastPlot<65)return;lastPlot=now;
   if(mode===4){
     history.push(visible&&!holding?dualAngles:[null,null]);if(history.length>150)history.shift();
     $('reading').textContent=history.at(-1).map(x=>x===null?'—':x.toFixed(1)+'°').join(' / ');
     const c=$('trace').getContext('2d');c.clearRect(0,0,1000,90);
     ['#5dffcf','#ffb23e'].forEach((color,i)=>{
       c.strokeStyle=color;c.lineWidth=2;c.beginPath();
       history.forEach((row,n)=>{if(row[i]!==null)c[n&&history[n-1][i]!==null?'lineTo':'moveTo'](999-(history.length-1-n)*6.6,85-row[i]*.5)});
       c.stroke();
     });
     return;
   }
   const value=visible&&!holding?(mode===0?pos[2]:mode===3?angle:bends[1]*100):null;
   history.push(value);if(history.length>150)history.shift();
   $('reading').textContent=value===null?'—':value.toFixed(1);
   const c=$('trace').getContext('2d');c.clearRect(0,0,1000,90);
   c.strokeStyle='#30485b';c.beginPath();c.moveTo(0,45);c.lineTo(1000,45);c.stroke();
   c.strokeStyle='#74ebcb';c.lineWidth=2;c.beginPath();
   history.forEach((v,i)=>{if(v===null)return;const y=mode===0?45-40*v/Math.max(10,...history.map(Math.abs)):85-v*80/(mode===3?180:100);
    c[i&&history[i-1]!==null?'lineTo':'moveTo'](999-(history.length-1-i)*6.6,y)});
   c.stroke();
 }
 progress();preview();poll();requestAnimationFrame(animate);
}

window.addEventListener('hashchange',()=>location.reload());
if (location.hash.split('?')[0]==='#hand') {
  handApp();
} else {
  const handLink=document.createElement('a');
  handLink.href='#hand';
  handLink.textContent='三维手部 ↗';
  handLink.style.cssText='color:#73ebcb;margin-left:20px';
  document.querySelector('body>p').append(handLink);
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

}
})();
