// Draw actual SUMO lane centerlines and internal turning curves.
import {drawCityOverlay} from './city-view.js';
import {recordedSignals} from './native-signal-view.js';
export function projection(canvas, zoom, camera, meta) {
 const bounds=meta?.bounds,ww=bounds?bounds[2]-bounds[0]+220:1200,hh=bounds?bounds[3]-bounds[1]+220:1200;
 const scale=Math.min(canvas.width/ww,canvas.height/hh)*zoom;
 return {scale,x:v=>canvas.width/2+(v-camera.x)*scale,y:v=>canvas.height/2-(v-camera.y)*scale};
}
export function renderMap(canvas,frame,zoom,selected,camera,selection){
 const ctx=canvas.getContext('2d'),w=canvas.width,h=canvas.height;
 ctx.clearRect(0,0,w,h);ctx.fillStyle='#0c1924';ctx.fillRect(0,0,w,h);
 ctx.strokeStyle='#193042';ctx.lineWidth=1;
 for(let i=0;i<w;i+=55){ctx.beginPath();ctx.moveTo(i,0);ctx.lineTo(i,h);ctx.stroke();}
 for(let i=0;i<h;i+=55){ctx.beginPath();ctx.moveTo(0,i);ctx.lineTo(w,i);ctx.stroke();}
 if(!frame){ctx.fillStyle='#a3bac9';ctx.font='20px Microsoft JhengHei';ctx.textAlign='center';ctx.fillText('開始實驗，或從下方開啟保存結果',w/2,h/2);return;}
 const meta=frame.scenario,view=projection(canvas,zoom,camera,meta),{scale,x:px,y:py}=view;
 const path=points=>{ctx.beginPath();points.forEach((p,i)=>i?ctx.lineTo(px(p[0]),py(p[1])):ctx.moveTo(px(p[0]),py(p[1])));};
 ctx.lineCap='butt';
 if(meta.lane_shapes){
  for(const lane of meta.lane_shapes){path(lane.shape);ctx.strokeStyle=lane.edge.startsWith(':')?'#203d4a':'#365264';ctx.lineWidth=lane.width*scale;ctx.stroke();}
  for(const lane of meta.lane_shapes){
   if(lane.edge.startsWith(':'))continue;
   path(lane.shape);ctx.strokeStyle='#b6ccdb66';ctx.lineWidth=Math.max(.4,.16*scale);ctx.setLineDash([3*scale,6*scale]);ctx.stroke();ctx.setLineDash([]);
  }
  // Turn arrows correspond to the explicit lane-to-lane connection rules.
  if(zoom>=2){
   for(const lane of meta.lane_shapes){
    const rules=meta.movements.filter(m=>m.incoming===lane.edge&&m.lanes.includes(Number(lane.id.split('_').at(-1))));
    if(!rules.length)continue;
    const a=lane.shape.at(-2),b=lane.shape.at(-1);if(!a||!b)continue;
    const dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy),offset=Math.min(30,len*.6);
    ctx.save();ctx.translate(px(b[0]-dx/len*offset),py(b[1]-dy/len*offset));ctx.rotate(Math.atan2(-dy,dx)+Math.PI/2);
    ctx.font=`bold ${Math.max(10,3.4*scale)}px Segoe UI`;ctx.fillStyle='#d4e6ee';ctx.textAlign='center';
    const arrows={s:'↑',l:'↰',r:'↱'};ctx.fillText(rules.map(r=>arrows[r.turn]).join(''),0,0);ctx.restore();
   }
  }
 }else{
  ctx.strokeStyle='#334e60';ctx.lineWidth=25*scale;
  for(const e of meta.edges){path([meta.points[e.source],meta.points[e.target]]);ctx.stroke();}
 }
 drawCityOverlay(ctx,view,frame,selection,selected);
 for(const j of frame.junctions){
  const [x,y]=meta.points[j.intersection_id],profile=meta.profiles?.[j.intersection_id];
  ctx.fillStyle='#e5eef4';ctx.textAlign='left';ctx.font='bold 15px Microsoft JhengHei';
  const compact=!!meta.regions&&zoom<2,labelX=px(x)+(compact?6:Math.max(22,(profile||1)*3.2*scale+14)),labelY=py(y)-(compact?10:Math.max(25,(profile||1)*3.2*scale+14)+25);
  ctx.font=compact?'11px Microsoft JhengHei':'bold 15px Microsoft JhengHei';
  const label=compact?j.intersection_id:`${j.intersection_id}${profile?' · '+profile+' 車道':''}`;
  ctx.fillStyle='#0c1924df';ctx.fillRect(labelX-2,labelY-12,ctx.measureText(label).width+4,16);ctx.fillStyle='#e5eef4';ctx.fillText(label,labelX,labelY);
  ctx.font='11px Microsoft JhengHei';ctx.fillStyle=frame.mode==='reservation'?'#83baff':j.stage==='green'?'#79e6ce':j.stage==='yellow'?'#f5b265':'#ef7974';
  const adaptive=j.decision?.adaptive;
  const controlLabel=adaptive?`無燈號 · ${adaptive.strategy==='advance'?'遠處調速':adaptive.stage==='clearing'?'清空前組':adaptive.group==null?'等待出口空間':'成組放行 '+adaptive.group}`:j.phase_name;
  if(!compact&&controlLabel)ctx.fillText(controlLabel,labelX,labelY+18);
  const signals=frame.mode==='reservation'?[]:(meta.movements?.filter(m=>m.junction===j.intersection_id)||[]);
  const recorded=recordedSignals(j,meta);
  for(const edge of new Set(signals.map(m=>m.incoming))){
   for(const lane of (meta.lane_shapes||[]).filter(l=>l.edge===edge)){
    const states=recorded.signals.filter(s=>s.lane===lane.id).map(s=>s.state);ctx.fillStyle=states.includes('G')?'#79e6ce':states.includes('y')?'#f5b265':states.length?'#ef7974':'#93a9b9';const p=lane.shape.at(-1);ctx.beginPath();ctx.arc(px(p[0]),py(p[1]),Math.max(2,scale*.8),0,Math.PI*2);ctx.fill();
   }
  }
 }
 for(const i of frame.incidents||[]){if(i.status==='cleared'||i.x==null)continue;ctx.strokeStyle='#ff7e76';ctx.lineWidth=2;ctx.strokeRect(px(i.x)-12,py(i.y)-12,24,24);ctx.fillStyle='#ffaaa4';ctx.font='12px Microsoft JhengHei';ctx.fillText('故障 / '+i.status,Math.max(8,Math.min(w-150,px(i.x)+18)),Math.max(18,Math.min(h-12,py(i.y)+24)));}
 for(const v of frame.vehicles){ctx.save();ctx.translate(px(v.x),py(v.y));ctx.rotate((v.angle-90)*Math.PI/180);ctx.fillStyle=v.id===selected?'#fff':v.type==='tow'?'#83baff':v.speed<.1?'#f8b86b':'#79e6ce';ctx.fillRect(-Math.max(2,2.5*scale),-Math.max(1,scale),Math.max(4,(v.type==='tow'?7:5)*scale),Math.max(2,2*scale));ctx.restore();}
 if(selected){const v=frame.vehicles.find(v=>v.id===selected);if(v){ctx.strokeStyle='#fff';ctx.lineWidth=2;ctx.beginPath();ctx.arc(px(v.x),py(v.y),10,0,Math.PI*2);ctx.stroke();}}
}
