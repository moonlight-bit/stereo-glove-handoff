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

