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
