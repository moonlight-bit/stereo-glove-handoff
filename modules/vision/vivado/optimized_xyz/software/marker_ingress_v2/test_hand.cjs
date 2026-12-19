const assert=require('node:assert/strict');
const {fk,norm,sub,joint,quat,matrix,smooth,eye,rad,sizes}=require('./hand_math.js');
const near=(a,b)=>assert(Math.abs(a-b)<1e-7,[a,b].join(' vs '));
for(let n=0;n<=100;n++){
 const p=fk(Array(5).fill(n/100));assert.equal(p.length,21);
 sizes.forEach((row,i)=>row.forEach((len,j)=>{
   const idx=1+i*4+j;near(norm(sub(p[idx],p[idx+1])),len);
 }));
}
for(let a of [0,15,45,90,110])near(joint(fk([0,0,0,0,0],a).slice(5,8)),a);
assert.equal(joint([[0,0,0],[0,0,0],[12,0,1]]),null);
const rot=a=>matrix([Math.cos(a*rad/2),0,Math.sin(a*rad/2),0]);
for(let a=-180;a<=180;a++){
 const r=rot(a);matrix(quat(r)).flat().forEach((x,i)=>near(x,r.flat()[i]));
}
const p=a=>[[0,0,0],rot(a)];
assert(smooth(p(179),p(-179),.06)[1][0][0]<-.99);
assert.deepEqual(smooth(p(0),p(90),.4),p(90));
console.log('Kinematics, bend, wrap and reacquisition checks passed');
if(process.argv[2]){
 const {samples,dt}=JSON.parse(require('fs').readFileSync(process.argv[2]));
 let prev=null,last=0;const raw=[],filtered=[];
 for(const [ms,[id,t,v]] of samples){
  if(!v){prev=null;continue}
  prev=smooth(prev,v,t-last);last=t;
  for(const [data,[pos,[a,b,c]]] of [[raw,v],[filtered,prev]]){
    data.push([...pos,Math.atan2(c[1],c[2])/rad,Math.atan2(-c[0],Math.hypot(c[1],c[2]))/rad,Math.atan2(b[0],a[0])/rad]);
  }
 }
 // Circular deviations about the first observation guard against wrap.
 for(const data of [raw,filtered])console.log(data[0].map((x,i)=>{
   const d=data.map(row=>i<3?row[i]-x:((row[i]-x+540)%360)-180);
   const avg=d.reduce((u,v)=>u+v)/d.length;
   return Math.sqrt(d.reduce((s,y)=>s+(y-avg)**2,0)/d.length).toFixed(3);
 }));
 console.log('valid Hz',raw.length*1000/dt);
}
