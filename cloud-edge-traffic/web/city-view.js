// Normal-product OD selection, regional telemetry and persisted journey results.
export class CityView {
 constructor(api,onPreview,onChange){
  this.api=api;this.onPreview=onPreview;this.onChange=onChange;
  this.meta=null;this.route=[];this.picking='origin';this.request=0;this.loadedRun='';
 }
 async init(){
  this.meta=await this.api('/api/network');
  document.querySelector('#read-cloud-history').onclick=()=>this.history();
  for(const name of ['origin','destination']){
   const select=document.querySelector(`[name="${name}"]`);
   for(const id of [...Object.keys(this.meta.junctions),...Object.keys(this.meta.gates)]){
    const label=this.meta.profiles[id]?`${id} · ${this.meta.regions[id]} · ${this.meta.profiles[id]} 車道`:`${id} · 城市出入口`;
    select.add(new Option(label,id));
   }
   select.value=name==='origin'?'W1':'E2';select.onchange=()=>this.plan();
  }
  for(const kind of ['vehicle','origin','destination'])document.querySelector(`#pick-${kind}`).onclick=()=>this.setPicking(kind);
  const gates=document.querySelector('#city-gates');
  for(const id of Object.keys(this.meta.gates)){const b=document.createElement('button');b.type='button';b.className='quiet';b.textContent=id+' 出入口';b.onclick=()=>{if(this.picking==='vehicle')this.setPicking('destination');this.pick(id);};gates.append(b);}
  const focus=document.querySelector('#focus-node');
  for(const [id,n]of Object.entries(this.meta.profiles))focus.add(new Option(`${id} · ${n} 車道`,id));
  await this.plan();
 }
 setPicking(kind){this.picking=kind;for(const k of ['vehicle','origin','destination'])document.querySelector('#pick-'+k).setAttribute('aria-pressed',k===kind);}
 pick(id){if(this.picking==='vehicle')return false;document.querySelector(`[name="${this.picking}"]`).value=id;this.setPicking(this.picking==='origin'?'destination':'origin');this.plan();return true;}
 selection(){return {origin:document.querySelector('[name="origin"]').value,destination:document.querySelector('[name="destination"]').value,route:this.route};}
 async plan(){
  const request=++this.request,selection=this.selection();
  this.onChange();
  if(selection.origin===selection.destination){this.route=[];document.querySelector('#od-detail').textContent='請選擇不同的起點與終點。';this.onChange();return;}
  try{
   const data=await this.api('/api/route',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(selection)});
   if(request!==this.request)return;this.route=data.routes[0]?.edges||[];
   document.querySelector('#od-detail').textContent=`${selection.origin} → ${selection.destination} · ${data.routes.length} 條合法候選。參考路徑使用實際 SUMO 路網；啟動後由協調器安排。`;
   this.onPreview({run_id:'network-preview',mode:'reservation',time:0,active:0,arrived:0,pending:0,vehicles:[],incidents:[],scenario:this.meta,junctions:Object.keys(this.meta.junctions).map(id=>({intersection_id:id,profile:this.meta.profiles[id]}))});this.onChange();
  }catch(e){if(request===this.request)document.querySelector('#od-detail').textContent='路徑讀取失敗：'+e.message;}
 }
 show(frame){
  const section=document.querySelector('#city-coordination');section.hidden=!frame.city;
  if(!frame.city)return;
  const city=frame.city;
  document.querySelector('#global-detail').textContent=`城市雲版本 ${city.global_version} · ${city.cloud_connected?'連線中':'區域本地降級'} · 雲端 ${city.metrics.cloud_requests||0} / 區域 ${city.metrics.region_requests||0} 次請求 · 主動改道 ${city.metrics.global_reroutes||0} 次 · 模擬回覆延遲 ${city.cloud_delay_seconds||0}s · 過期 ${city.metrics.expired_cloud_plans||0} 輪`;
  const root=document.querySelector('#region-list');root.replaceChildren();
  for(const [name,region]of Object.entries(city.regions)){
   const el=document.createElement('article');el.className='junction';
   const title=document.createElement('h3');title.textContent=`${name} · ${region.junction_count} 口`;
   const line=document.createElement('p');line.textContent=`協調 ${region.coordination} · ${region.handoffs.length} 條下游接收鏈`;
   const window=document.createElement('p');const sample=region.handoffs.find(h=>h.estimated_arrival_range);
   window.textContent=sample?`${sample.from} → ${sample.to} · 預估 ${sample.estimated_arrival_range.join('–')} s · 配額 ${sample.quota_per_2s}/2s`:'等待車輛進入相鄰道路';
   el.append(title,line,window);root.append(el);
  }
 }
 async journeys(run,completed){
  if(!run||run==='network-preview')return;
  const key=run+':'+completed;if(key===this.loadedRun)return;
  try{
   const data=await this.api('/api/journeys?run='+encodeURIComponent(run));
   if(this.activeRun&&this.activeRun!==run)return;
   this.loadedRun=key;const s=data.summary;
   document.querySelector('#eta-summary').textContent=`實際抵達 ${s.completed_trips}/${s.requested_trips} · 可比較完整批次 ${s.comparable_cohorts} · 60 秒內 ${s.within_60_cohorts} 批 · 抵達差 P95 ${s.arrival_spread_p95_seconds??'—'} s · 原始 ETA 絕對誤差 P95 ${s.original_eta_absolute_error_p95_seconds??'—'} s`;
   const list=document.querySelector('#journey-list');list.replaceChildren();
   for(const t of data.trips.slice(0,40)){const tr=document.createElement('tr');for(const value of [t.vehicle_id,`${t.origin} → ${t.destination}`,t.first_eta.toFixed(1),t.actual_arrival??'尚未抵達',t.original_eta_error??'—']){const td=document.createElement('td');td.textContent=value;tr.append(td);}list.append(tr);}
   const cohorts=document.querySelector('#cohort-list');cohorts.replaceChildren();
   for(const g of data.cohorts.filter(g=>g.demand>=2).slice(0,20)){const item=document.createElement('li');item.textContent=`${g.cohort} · 抵達 ${g.completed}/${g.demand} · 差 ${g.arrival_spread_seconds??'—'} s · 初配 ${g.distinct_assigned_routes} 種路線 · ${g.fully_observed?(g.within_60_seconds?'60 秒內':'超過 60 秒'):'批次尚未完整'}`;cohorts.append(item);}
   document.querySelector('#journey-count').textContent=`前 ${Math.min(40,data.trips.length)} 筆，全部旅程保存於本場 journeys.json`;
  }catch(e){if(completed)document.querySelector('#eta-summary').textContent='本場屬四路口版本，或旅程結果尚未就緒。';}
 }
 async history(){
  const target=document.querySelector('#cloud-history-status');
  if(!this.activeRun||this.activeRun==='network-preview'){target.textContent='請先啟動或回放一場城市實驗。';return;}
  try{const data=await this.api('/api/cloud-history?run='+encodeURIComponent(this.activeRun)),latest=data.items[0];if(!latest){target.textContent='這場的城市雲保存紀錄尚未就緒。';return;}
   const junctions=Object.values(latest.junctions||{}),queue=junctions.reduce((sum,j)=>sum+Object.values(j.incoming_queues||{}).reduce((a,b)=>a+b,0),0);
   target.textContent=`資料庫已保存 ${data.stored_updates} 輪 · 最新 ${latest.simulation_time} s · ${junctions.length} 個路口 · 排隊 ${queue} 輛 · ${Object.keys(latest.roads||{}).length} 條有車道路`;
  }catch(e){target.textContent=e.message;}
 }
}

export function drawCityOverlay(ctx,projection,frame,selection,selected){
 const meta=frame.scenario;if(!meta.regions)return;
 const {x:px,y:py,scale}=projection;
 ctx.save();ctx.strokeStyle='#6e8b9b55';ctx.lineWidth=1;ctx.setLineDash([5,5]);
 for(const [a,b]of [[[1300,150],[1300,1650]],[[150,900],[2450,900]]]){ctx.beginPath();ctx.moveTo(px(a[0]),py(a[1]));ctx.lineTo(px(b[0]),py(b[1]));ctx.stroke();}ctx.setLineDash([]);
 ctx.font='12px Microsoft JhengHei';ctx.fillStyle='#9eb7c6';
 for(const [name,x,y]of [['RA',500,1690],['RB',1700,1690],['RC',500,520],['RD',1700,520]])ctx.fillText(name,px(x),py(y));
 const car=frame.vehicles.find(v=>v.id===selected),route=car?.route||selection?.route||[];
 ctx.strokeStyle=car?'#f6cb81':'#83baff';ctx.lineWidth=3;ctx.globalAlpha=.8;
 for(const edge of route){const lane=meta.lane_shapes.find(l=>l.edge===edge);if(!lane)continue;ctx.beginPath();lane.shape.forEach((p,i)=>i?ctx.lineTo(px(p[0]),py(p[1])):ctx.moveTo(px(p[0]),py(p[1])));ctx.stroke();}
 ctx.globalAlpha=1;ctx.textAlign='center';ctx.font='12px Microsoft JhengHei';
 for(const id of Object.keys(meta.gates)){const p=meta.points[id];ctx.fillStyle='#102c40';ctx.fillRect(px(p[0])-14,py(p[1])-10,28,20);ctx.fillStyle='#d8ecf8';ctx.fillText(id,px(p[0]),py(p[1])+4);}
 for(const [id,label]of [[selection?.origin,'起'],[selection?.destination,'終']]){const p=meta.points[id];if(!p)continue;ctx.strokeStyle=label==='起'?'#79e6ce':'#f6cb81';ctx.lineWidth=2;ctx.beginPath();ctx.arc(px(p[0]),py(p[1]),Math.max(10,7*scale),0,Math.PI*2);ctx.stroke();ctx.fillStyle='#e5eef4';ctx.fillText(label,px(p[0]),py(p[1])-15);}
 ctx.restore();
}
