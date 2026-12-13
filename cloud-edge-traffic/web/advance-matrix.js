const labels={commute:'一般通勤',offpeak:'離峰',surge:'集中車潮',random:'隨機故障',fixed:'普通紅綠燈',local:'智慧紅綠燈',reservation:'遠處逐車預約'};
const f=n=>n==null?'—':Number(n).toLocaleString('zh-TW',{maximumFractionDigits:2});
export function initAdvanceMatrix(api,name='advance'){
 let data=null;
 function render(){
  const root=document.querySelector(`#${name}-data`);root.replaceChildren();
  if(!data||data.status!=='complete'){root.textContent=data?.message||'完整比較正在收集中。';return;}
  const intro=document.createElement('p');intro.textContent=`${data.cells.length} 格 · ${data.runs.length} 場真正 SUMO · 同情境共用 OD／初始路線 · 每格一組配對種子 · 程式 ${data.source_hash.slice(0,12)}。隨機故障共用機率與種子，實際觸發對象隨車流變化。`;root.append(intro);
  const wrap=document.createElement('div');wrap.className='table-scroll';
  const table=document.createElement('table');table.innerHTML='<thead><tr><th>情境／控制／路口</th><th>通行次數 完成／未完</th><th>路口平均／P95停車 s</th><th>不停車通過 %</th><th>相關旅程 完成／路上未完／未發車</th><th>全部相關需求截點耗時 s</th><th>發車端等待 車秒</th><th>其中城外等待 車秒</th><th>實際資料</th></tr></thead>';
  const body=document.createElement('tbody');body.id=`${name}-rows`;
  for(const row of data.cells.filter(r=>document.querySelector(`#${name}-filter`).value==='all'||r.scenario===document.querySelector(`#${name}-filter`).value)){
   const tr=document.createElement('tr');tr.dataset.run=row.run_id;tr.dataset.profile=row.profile;
   const values=[`${labels[row.scenario]}／${name==='hybrid'&&row.mode==='reservation'?'無燈號自適應':labels[row.mode]}／${{1:'小',2:'中',3:'大'}[row.profile]}`,
    `${row.completed_passes}／${row.unfinished_approaches}`,`${f(row.mean_approach_stop_seconds)}／${f(row.p95_approach_stop_seconds)}`,
    f(row.stop_free_percent),`${row.cohort_completed}／${row.cohort_unfinished}／${row.cohort_not_inserted}`,
    f(row.restricted_mean_elapsed_seconds),f(row.pending_vehicle_seconds),f(row.exterior_pending_vehicle_seconds)];
   for(const value of values){const td=document.createElement('td');td.textContent=value;tr.append(td);}
   const td=document.createElement('td'),a=document.createElement('a');a.href=`/api/${name}-matrix`;a.textContent=row.run_id;td.append(a);tr.append(td);body.append(tr);
  }
  table.append(body);wrap.append(table);root.append(wrap);
  const note=document.createElement('p');note.textContent='「截點耗時」包含已完成旅程的實際耗時，以及未完成需求累積到模擬截止的時間；未完成者的最終耗時仍會增加。城外等待只計城市邊界入口，發車端等待另含市內起點。此表描述本組車流，跨種子穩定性須另行擴充。';root.append(note);
 }
 document.querySelector(`#read-${name}`).onclick=async()=>{try{data=await api(`/api/${name}-matrix`);render();}catch(e){document.querySelector(`#${name}-data`).textContent=e.message;}};
 document.querySelector(`#${name}-filter`).onchange=render;
}
