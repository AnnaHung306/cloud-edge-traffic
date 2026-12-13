import {formatSpeed} from './speed-units.js';

export function reservationDetails(frame,id){
 const alignment=frame.alignment_guidance?.[id];
 const merge=alignment||frame.merge_guidance?.[id];
 if(merge){const stage={alignment_yield:'讓出換道空間',alignment_wait:'上游等待對齊車道',disappearing_lane:'縮道前等候',merge_stage:'隊首先前移，留出換道空間',yield_gap:'路內上游讓出併道空檔',changing:'低速連續換道'}[merge.stage]||merge.stage;return `${alignment?'路口前車道對齊':'縮道協調'} · ${stage}${merge.target_lane===undefined?'':` · 目標車道 ${merge.target_lane+1}`}${merge.stop_position===undefined?'':` · 等待位置 ${merge.stop_position.toFixed(1)} m`}${merge.speed_ceiling_mps===null||merge.speed_ceiling_mps===undefined?'':` · 速度上限 ${formatSpeed(merge.speed_ceiling_mps)}`} · 保留原生跟車與車身淨空檢查`;}
 const command=frame.junctions.flatMap(j=>j.decision.vehicle_commands||[]).find(c=>c.vehicle_id===id);
 const ticket=command?.reservation||frame.junctions.flatMap(j=>j.decision.slots||[]).find(t=>t.vehicle_id===id);
 if(!command&&!ticket)return '車輛依跟車與安全換道規則行駛；接近路口時申請預約。';
 const strategy=command?.control_strategy==='platoon'?'成組放行 · ':'';
 const base=command?`${strategy}${command.action} · 車道 ${command.target_lane+1} · 速度指令 ${formatSpeed(command.speed_ceiling_mps)}`:'依已核准預約完成路口通行';
 const plan=command?.appointment||ticket?.advance_appointment||(ticket?.state==='planned'?ticket:null);
 const advance=plan?`｜遠處預約 ${plan.first_booking_distance_m.toFixed(1)} m · 當時 ${formatSpeed(plan.first_booking_speed_mps)}｜預定進入 ${(plan.entry_target_ms/1000).toFixed(1)} s · 接近時另驗安全放行`:'';
 const why=command?.reason==='wait_adaptive_group'?'｜等待目前車組完成':command?.reason==='clearing_previous_group'?'｜先清空上一車組':command?.physical_gate_reason?`｜安全檢查：${command.physical_gate_reason}`:'';
 return ticket?`${base}${advance}｜資源時窗 ${(ticket.slot_start_ms/1000).toFixed(1)}–${(ticket.slot_end_ms/1000).toFixed(1)} s｜進入目標 ${(ticket.entry_target_ms/1000).toFixed(1)} s｜${ticket.physical_state||ticket.state}｜通行紀錄 ${ticket.ticket_id}${why}`:base+why+'｜等待安全放行';
}
export function showSlots(frame,onPick){
 const root=document.querySelector('#reservation-slots');root.replaceChildren();
 const active=frame.junctions.flatMap(j=>(j.decision.slots||[]).map(s=>({...s,junction:j.intersection_id})));
 document.querySelector('#reservation-heading').textContent=frame.mode==='reservation'?`逐車預約 · ${active.length} 張預定／放行時窗`:'號誌對照實驗';
 const adaptive=frame.junctions.map(j=>j.decision.adaptive).filter(Boolean);
 if(adaptive.length)document.querySelector('#reservation-heading').textContent=`無燈號智慧調度 · 遠處調速 ${adaptive.filter(a=>a.strategy==='advance').length} 口／成組放行 ${adaptive.filter(a=>a.strategy==='platoon').length} 口／清空協調 ${adaptive.filter(a=>a.stage==='clearing').length} 口`;
 if(frame.mode!=='reservation'){root.textContent='從控制方法選擇「逐車預約」，查看各車的實際時窗。';return;}
 if(!active.length){root.textContent=adaptive.length?'等待安全放行；順暢時預約調速，壅塞時成組通行。':'等待車輛接近；取得時窗後在此顯示。';return;}
 for(const slot of active.slice(0,24)){
  const li=document.createElement('li'),button=document.createElement('button');button.className='quiet';button.textContent=`${slot.junction} · ${slot.vehicle_id}`;button.onclick=()=>onPick(slot.vehicle_id);
  const detail=document.createElement('span');detail.textContent=`${(slot.slot_start_ms/1000).toFixed(1)}–${(slot.slot_end_ms/1000).toFixed(1)} s · 進入目標 ${(slot.entry_target_ms/1000).toFixed(1)} s · ${slot.physical_state||slot.state}`;
  li.append(button,detail);root.append(li);
 }
}
