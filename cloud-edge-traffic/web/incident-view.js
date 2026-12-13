import {formatSpeed} from './speed-units.js';

const statusNames={braking:'安全煞停中',reported:'已通報',dispatched:'維修車前往中',on_scene:'到場維修中',cleared:'已清障恢復'};

export function showIncidents(container,frame){
 const nodes=[],settings=frame.incident_settings;
 if(settings){const p=document.createElement('p');p.textContent=settings.incident_mode==='off'?'本場關閉故障。':`事件種子 ${settings.incident_seed} · ${settings.incident_seed_source==='automatic'?'本場自動抽取':'指定重播'} · 每合格車秒機率 ${settings.breakdown_rate} · 最多 ${settings.max_incidents} 件`;nodes.push(p);}
 for(const item of frame.incidents||[]){
  const response=frame.city?.incident_responses?.[item.incident_id]||{},p=document.createElement('p');
  p.textContent=`${item.incident_id} · ${item.trigger==='random_probability'?'隨機故障':item.trigger==='legacy_drill'?'舊版指定演練':'故障紀錄'} · ${item.created_at}s · ${item.lane} · ${statusNames[item.status]||item.status} · ${item.tow_id||'等待派遣'}。近車併道完成 ${item.local_merged_vehicles||0} 次；區域節流檢查 ${response.regional_hold_samples||0} 筆；全域避開事故 ${response.unique_rerouted_vehicles||0} 輛。`;
  if(item.rescue_access==='park_and_walk')p.textContent+=` 受阻救援：安全停靠，最後 ${item.crew_walk_distance_m} 公尺依 ${formatSpeed(item.crew_walk_speed_mps)} 計算人員步行時間。`;
  nodes.push(p);
 }
 if(!(frame.incidents||[]).length){const p=document.createElement('p');p.textContent='目前沒有故障通報；隨機模式依實際車輛與機率觸發。';nodes.push(p);}
 container.replaceChildren(...nodes);
}
