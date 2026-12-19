// Run the repository's actual FK and capture hand_view.js' private projection in a VM.
const path = require('node:path');
const fs = require('node:fs');
const vm = require('node:vm');
const root = path.join(__dirname, '../vision/vivado/optimized_xyz/software/marker_ingress_v2');
const HandMath = require(path.join(root,'hand_math.js'));
const source = fs.readFileSync(path.join(root,'hand_view.js'),'utf8');
if (!source.includes('const queue=[];')) throw Error('review hand_view.js before using this reference');
const ctx={HandMath};
vm.runInNewContext(source.replace('const queue=[];', 'return points.map(p=>project(world(p)));'),ctx);
const canvas={width:320,height:320,getContext:()=>({setTransform(){},clearRect(){}})};
let seed=12345;
function rand(){seed=(Math.imul(1664525,seed)+1013904223)>>>0;return seed/4294967296}
for(let j=0;j<128;j++) {
  const bend=Array.from({length:5},()=>rand()*1.4-.2);
  const angle=[j%3===0?null:j%3===1?0:170*rand(),j%4===0?0:j%4===1?null:150*rand()];
  const rot=HandMath.matrix([Math.cos(j*.1),0,Math.sin(j*.1),0]);
  const shift=[rand()*160-80,rand()*100-50,rand()*1200-1000];
  const p=HandMath.fk(bend,...angle);
  const projected=ctx.drawHand(canvas,p,rot,shift,false);
  console.log(JSON.stringify({bend,angle,rot,shift,p,projected}));
}
