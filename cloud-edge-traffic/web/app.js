import {initAdvanceMatrix} from './advance-matrix.js';
import {initImprovementView} from './improvement-view.js';
import {syncExperimentOptions,deploymentLabel} from './experiment-options.js';
import {initPeakView,showFlow} from './peak-view.js';
import {initResearchView} from './research-view.js';
import {showIncidents} from './incident-view.js';
import {reservationDetails,showSlots} from './reservation-view.js';
import {renderMap,projection} from './map.js';
import {CityView} from './city-view.js';
import {attachGlassRefraction} from './vendor/glass-refraction.mjs';
import {formatSpeed} from './speed-units.js';
const $=s=>document.querySelector(s),canvas=$('#map');
let current=null,zoom=1,selected='',replay=null,lastStatus='',replayRequest=0,replayController=null,connectionLost=false,mapNetwork='',replayTimer=null;
const camera={x:1300,y:900};
const names={reservation:'逐車預約（無號誌）',fixed:'固定號誌',local:'路側自適應',cloud:'雲端協調'};
const fmt=(v,d=1)=>v==null?'—':Number(v).toLocaleString('zh-TW',{maximumFractionDigits:d});
async function api(url,options){const r=await fetch(url,options),v=await r.json();if(!r.ok)throw Error(({'select distinct valid origin and destination':'起點與終點請選擇不同的合法位置。','invalid experiment range':'請檢查車輛數量與時間設定。','an experiment is already running':'目前有實驗執行中，請等候完成。'})[v.error]||v.error||r.status);return v;}
const city=new CityView(api,frame=>{if(!current||current.run_id==='network-preview'){current=frame;fit(frame);draw();}},()=>draw());
function fit(frame){const key=frame.scenario.schema;if(key===mapNetwork)return;mapNetwork=key;const b=frame.scenario.bounds;camera.x=b?(b[0]+b[2])/2:500;camera.y=b?(b[1]+b[3])/2:500;zoom=1;}
function draw(){
 renderMap(canvas,current,zoom,selected,camera,city.meta?city.selection():null);
 if(selected&&current){const v=current.vehicles.find(v=>v.id===selected);if(v){$('#selected').textContent=`${v.id} · ${formatSpeed(v.speed)} · ${v.lane||''}`;const command=current.junctions.flatMap(j=>j.decision?.vehicle_commands||[]).find(c=>c.vehicle_id===selected);$('#command-detail').textContent=(current.mode==='reservation'||current.merge_guidance?.[selected])?reservationDetails(current,selected):command?`${command.action} · 車道 ${command.target_lane+1} · 速限 ${formatSpeed(command.speed_ceiling_mps)} · 有效至 ${command.valid_until}s`:'依 SUMO 跟車與合法車道規則行駛。';}}
}
function show(frame,isReplay=false){
 if(!frame)return;showFlow(frame);fit(frame);current=frame;city.activeRun=frame.run_id;city.show(frame);
 $('#map-title').textContent=frame.scenario.regions?'24 路口城市交通實驗':'四路口交通比較';document.querySelector('.engine').textContent='ECLIPSE SUMO · '+frame.junctions.length+' INTERSECTIONS';
 $('#sim-time').textContent=fmt(frame.time,1);$('#active').textContent=fmt(frame.active,0);$('#arrived').textContent=fmt(frame.arrived,0);$('#p95').textContent=fmt(frame.api_p95_ms,2);
 $('#run-label').textContent=names[frame.mode]+' · '+frame.run_id;$('#map-caption').textContent=`${isReplay?'保存結果回放':'本次即時 SUMO'} · ${fmt(frame.time,1)} s · ${frame.cloud_outage?'城市雲中斷':'交通模擬中'}`;
 $('#junctions').replaceChildren(...frame.junctions.map(j=>{const el=document.createElement('article');el.className='junction';const q=Object.values(j.incoming_queues||{}).reduce((a,b)=>a+b,0),d=j.decision||{};el.innerHTML=d.kind==='reservation'?`<h3>${j.intersection_id} · ${j.profile} 車道</h3><p>${d.adaptive?({advance:"遠處調速",platoon:"成組放行"}[d.adaptive.strategy])+" · "+(d.adaptive.strategy==="advance"?"行駛中調速":d.adaptive.stage==="clearing"?"清空前組":d.adaptive.group==null?"等待出口空間":"服務組 "+d.adaptive.group)+"<br>":""}排隊 ${q} 輛 · 核准 ${(d.slots||[]).length} 張</p><p>路口內 ${j.internal_vehicles||0} 輛</p><p class="${String(d.source).includes('degraded')?'degraded':''}">${d.source||'等待決策'}</p>`:`<h3>${j.intersection_id} · ${j.profile||1} 車道</h3><p>排隊 ${q} 輛 · ${j.phase_name||'等待決策'}</p><p>${d.source||''}</p>`;return el;}));
 $('#guidance-counts').textContent=Object.entries(frame.guidance_counts||{}).map(([k,v])=>k+' '+fmt(v,0)).join(' · ')||'等待路側指示';
 showIncidents($('#incident-list'),frame);
 showSlots(frame,id=>{selected=id;$('#vehicle').value=id;city.setPicking('vehicle');draw();});
 const picker=$('#vehicle');if(document.activeElement!==picker){picker.replaceChildren(new Option('選取目前車輛',''),...frame.vehicles.map(v=>new Option(`${v.id} · ${formatSpeed(v.speed)}`,v.id)));picker.value=selected;}
 if(frame.resources)$('#resources').replaceChildren(...Object.entries(frame.resources).map(([name,v])=>{const row=document.createElement('div');row.className='service-row';row.innerHTML=`<strong>${name}</strong><span>${fmt(v.rss_mb)} MB</span><span>CPU ${fmt(v.cpu_seconds,2)} s</span>`;return row;}));draw();
}
async function refreshRuns(){
 const data=await api('/api/runs');$('#runs').replaceChildren(...data.items.map(r=>{const tr=document.createElement('tr');tr.dataset.run=r.run_id;tr.innerHTML=`<td>${r.network==='city24'?'24口・'+r.coordination+' / ':''}${r.demand_profile&&r.demand_profile!=='legacy'?r.demand_profile+' / ':''}${r.control_location==='cloud'?'雲端控制 / ':''}${names[r.mode]}${r.mode==='reservation'?' · '+({hybrid:'無燈號自適應',advance:'遠處預約調速',convoy:'安全跟進',cruise:'接近速限',legacy:'舊版'}[r.reservation_policy]||'舊版'):''} / ${r.vehicles} / ${r.seed}${r.outage?' · 中斷':''}${r.cloud_delay_seconds?' · 延遲 '+r.cloud_delay_seconds+'s':''}${r.planner_location==='container'?' · 容器worker':''}${r.incident_mode==='demo'?' · 舊演練':r.incident_mode==='random'||r.incident_mode==='rare'?' · 隨機故障':''}${r.flow_case&&r.flow_case!=='mixed'?' · '+({parallel_right:'相容右轉',crossing:'交叉直行'}[r.flow_case]||r.flow_case):''}</td><td>${r.completed} / ${r.unfinished} / ${r.not_inserted}</td><td>${r.peak_active}</td><td>${fmt(r.flow_metrics?.completed_mean_physical_stop_seconds??r.mean_wait_seconds)} / ${fmt(r.flow_metrics?.completed_p95_physical_stop_seconds??r.p95_wait_seconds)}</td><td>${fmt(r.api_p95_ms,2)}</td><td>${fmt(r.wall_seconds)}</td><td>${r.colliding_vehicle_events} / ${r.teleports}</td><td><button class="quiet">回放</button></td>`;tr.querySelector('button').onclick=()=>loadReplay(r.run_id,0);return tr;}));
}
async function loadReplay(id,index){
 const request=++replayRequest,isNew=replay!==id;replay=id;replayController?.abort();replayController=new AbortController();
 try{const data=await api(`/api/replay?run=${encodeURIComponent(id)}&index=${index}`,{signal:replayController.signal});if(request!==replayRequest||replay!==id)return;$('#replay').hidden=false;$('#replay-name').textContent=id;$('#replay-range').max=Math.max(0,data.count-1);if(isNew)$('#replay-range').value=index;show(data.frame,true);city.journeys(id,true);}
 catch(e){if(e.name!=='AbortError'&&request===replayRequest&&replay===id)$('#action-status').textContent='回放讀取失敗：'+e.message;}
}
async function services(){const data=await api('/api/services'+(replay?'?run='+encodeURIComponent(replay):''));$('#services').replaceChildren(...Object.entries(data).map(([name,v])=>{const el=document.createElement('div');el.className='service-row';el.title=v.endpoint||'';el.innerHTML=`<strong>${name}</strong><span>${v.requests??'—'} requests</span><span>${v.status||('P95 '+fmt(v.p95_ms,2)+' ms')}</span>`;return el;}));}
async function poll(){
 try{const data=await api('/api/live');if(connectionLost){$('#action-status').textContent='連線已恢復。';connectionLost=false;}$('#status').textContent=({idle:'服務就緒',running:'實驗執行中',completed:'實驗已保存',failed:'執行失敗'})[data.status];$('#deployment').textContent=deploymentLabel(replay?current:data.frame,data.cloud_url,data.deployment==='remote-cloud');$('#start').disabled=data.status==='running';if(data.error)$('#action-status').textContent='實驗停止：'+data.error.trim().split('\n').at(-1);if(!replay&&data.frame)show(data.frame);if(data.status!==lastStatus){await refreshRuns();services().catch(e=>$('#action-status').textContent=e.message);lastStatus=data.status;}if(data.status==='completed'&&!replay)city.journeys(data.run_id,true);}
 catch(e){connectionLost=true;$('#status').textContent='無法連線';$('#action-status').textContent=e.message;}setTimeout(poll,900);
}
$('#experiment').onsubmit=async e=>{
 e.preventDefault();$('#start').disabled=true;const fd=new FormData(e.currentTarget),value=Object.fromEntries(fd);value.outage=fd.has('outage');value.coverage_mix=fd.has('coverage_mix');
 try{const data=await api('/api/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});replay=null;$('#replay').hidden=true;city.setPicking('vehicle');city.loadedRun='';$('#journey-list').replaceChildren();$('#eta-summary').textContent='SUMO 執行中；完成後以實際抵達時間計算。';$('#action-status').textContent='已啟動 '+data.run_id+' · 事件種子 '+data.config.incident_seed;current=null;selected='';mapNetwork='';draw();$('#map-caption').textContent='準備真正 SUMO 路網與逐車排程';for(const id of ['sim-time','active','arrived','p95'])$('#'+id).textContent='—';$('#city-coordination').hidden=true;$('#junctions').replaceChildren();}
 catch(e){$('#action-status').textContent=e.message;$('#start').disabled=false;}
};
$('#refresh-runs').onclick=()=>refreshRuns().catch(e=>$('#action-status').textContent=e.message);$('#refresh-services').onclick=()=>services().catch(e=>$('#action-status').textContent=e.message);
$('#vehicle').onchange=e=>{selected=e.target.value;city.setPicking('vehicle');draw();};$('#replay-range').oninput=e=>{const id=replay,index=Number(e.target.value);clearTimeout(replayTimer);replayController?.abort();++replayRequest;replayTimer=setTimeout(()=>{if(replay===id)loadReplay(id,index);},80);};$('#live-button').onclick=()=>{replay=null;$('#replay').hidden=true;};
for(const [id,fn]of [['zoom-in',()=>zoom=Math.min(6,zoom+.5)],['zoom-out',()=>zoom=Math.max(.5,zoom-.5)],['zoom-reset',()=>{mapNetwork='';if(current)fit(current);}]])$('#'+id).onclick=()=>{fn();draw();};
canvas.onclick=e=>{
 if(!current)return;const r=canvas.getBoundingClientRect(),x=(e.clientX-r.left)*canvas.width/r.width,y=(e.clientY-r.top)*canvas.height/r.height,view=projection(canvas,zoom,camera,current.scenario);
 if(current.scenario.regions&&city.picking!=='vehicle'){
  let place=null,best=22;for(const id of [...Object.keys(current.scenario.junctions),...Object.keys(current.scenario.gates)]){const p=current.scenario.points[id],d=Math.hypot(view.x(p[0])-x,view.y(p[1])-y);if(d<best){place=id;best=d;}}if(place)city.pick(place);return;
 }
 let best=null,dist=20;for(const v of current.vehicles){const d=Math.hypot(view.x(v.x)-x,view.y(v.y)-y);if(d<dist){dist=d;best=v;}}selected=best?.id||'';$('#vehicle').value=selected;draw();
};
$('#focus-node').onchange=e=>{const p=current?.scenario.points[e.target.value];if(p){camera.x=p[0];camera.y=p[1];zoom=4;draw();}};
for(const button of document.querySelectorAll('[data-focus]'))button.onclick=()=>{const p=current?.scenario.points[button.dataset.focus];if(p){camera.x=p[0];camera.y=p[1];zoom=4;draw();}};
$('[name="network"]').onchange=()=>{const small=$('[name="network"]').value==='four';$('[name="vehicles"]').max=small?'20000':'2000';document.querySelector('.od-panel').hidden=small;$('#legacy-focus').hidden=!small;for(const option of $('[name="mode"]').options)option.disabled=!small&&option.value==='cloud';$('[name="mode"]').value='reservation';current=null;mapNetwork='';syncExperimentOptions();if(!small)city.plan();draw();};
document.querySelector('[name="demand_profile"]').onchange=syncExperimentOptions;
document.querySelector('[name="demand_plan"]').onchange=syncExperimentOptions;
document.querySelector('[name="mode"]').addEventListener('change',syncExperimentOptions);
new ResizeObserver(()=>{const r=canvas.getBoundingClientRect();canvas.width=Math.round(r.width);canvas.height=Math.round(r.height);draw();}).observe(canvas);
for(const el of document.querySelectorAll('.glass'))attachGlassRefraction(el,{edgeWidth:18,strength:18,dispersion:.06});
city.init().then(()=>{$('[name="network"]').dispatchEvent(new Event('change'));poll();}).catch(e=>{$('#status').textContent='路網載入失敗';$('#action-status').textContent=e.message;});

initResearchView(api);
initImprovementView(api);initPeakView(api);

initAdvanceMatrix(api);
initAdvanceMatrix(api,'hybrid');
