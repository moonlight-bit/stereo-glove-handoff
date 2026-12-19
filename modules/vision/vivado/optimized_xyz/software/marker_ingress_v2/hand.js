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
