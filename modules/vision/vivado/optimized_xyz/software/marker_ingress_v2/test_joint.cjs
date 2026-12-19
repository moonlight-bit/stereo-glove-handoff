const {measure,fit,Filter}=require('./joint_filter.js'),assert=require('node:assert/strict');
function pose(deg,a=20,b=17){
 const r=deg*Math.PI/180;
 return measure([[0,0,40],[a/10,0,40],[(a+b*Math.cos(r))/10,0,40+b*Math.sin(r)/10]]);
}
for(const deg of [0,5,15,30,45,60,90,110]){
 assert(Math.abs(new Filter().read(pose(deg,23,19),1)-deg)<1e-5);
}
assert.equal(new Filter().read(pose(30,35,33),1),null);
assert.equal(measure(null),null);
assert.equal(measure([[0,0,20],[0,0,20],[1,2,20]]),null);
assert.equal(fit(Array(20).fill(pose(26))),null);
const profile=fit(Array(20).fill(pose(4))),f=new Filter(profile);
assert.equal(f.read(pose(4),1),0);
assert.equal(f.read(null,1.1),null);
assert(Math.abs(f.read(pose(60),2)-56)<1e-5);
assert.equal(f.read(pose(30),2),null);
console.log('Joint tests passed');
if(process.argv[2]){
 const fs=require('fs'),path=require('path'),dir=process.argv[2];
 const frames=fs.readdirSync(dir).filter(x=>/^pair_\d+\.json$/.test(x)).sort().map(x=>{
  const [t,,result]=JSON.parse(fs.readFileSync(path.join(dir,x)));
  return [t,measure(result?.cm)];
 });
 const profile=fit(frames.slice(0,20).map(r=>r[1]));
 assert(profile,'Unstable or incomplete calibration');
 const filter=new Filter(profile);
 const rows=frames.map(([t,s],i)=>[i+1,t-frames[0][0],s?.raw,filter.read(s,t)]);
 const valid=rows.filter(r=>r[3]!=null);
 console.log({profile,accepted:valid.length,total:rows.length,peak:valid.reduce((a,b)=>a[3]>b[3]?a:b),last:rows.at(-1)});
 if(process.argv[3])fs.writeFileSync(process.argv[3],'pair,seconds,raw_deg,filtered_deg\n'+rows.map(r=>r.map(x=>x==null?'':x.toFixed(4)).join(',')).join('\n'));
}
