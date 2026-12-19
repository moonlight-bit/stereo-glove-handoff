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
