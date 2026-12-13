export function showFlow(frame){
 const el=document.querySelector('#flow-live'),f=frame.flow;
 if(!f){el.textContent='此場次尚無尖離峰觀測資料。';return;}
 const mode={eco:'空路口節能',normal:'一般需求',peak:'尖峰密集排程'}[frame.city?.operating_mode]||f.operating_mode;
 el.textContent=`${mode} · 實際停等 ${f.stopped} 輛 · 已到出發時間但未插入 ${f.due_not_inserted} 輛 · 未來需求 ${f.future_demand} 輛 · 回堵鏈 ${f.spillback_corridors.join('、')||'無'} · 控制批次 ${f.controller_batches} 次 · 空路口省略計算 ${f.idle_control_skips} 次 · 排程核心 CPU 取樣 ${f.controller_cpu_seconds.toFixed(3)} 秒 · 累計模型油耗 ${f.fuel_g.toFixed(1)} g`;
}
export function initPeakView(api){
 const el=document.querySelector('#peak-data');
 async function refresh(){
  try{const data=await api('/api/peak-research');el.replaceChildren();
   if(data.status!=='complete'){el.textContent=data.message||'尖離峰比較尚在收集中。';return;}
   for(const item of data.answers){const h=document.createElement('h3');h.textContent=item.title;el.append(h);for(const text of item.lines){const p=document.createElement('p');p.textContent=text;el.append(p);}}
   const p=document.createElement('p');p.textContent=`來源 ${data.source_hash} · ${data.runs} 場 SUMO · 本機實測；遠端雲端延遲另行量測。`;el.append(p);
  }catch(error){el.textContent='讀取失敗：'+error.message;}
 }
 document.querySelector('#read-peak').onclick=refresh;refresh();
}
