export function initImprovementView(api){
 const root=document.querySelector('#improvement-data');
 async function refresh(){
  try{
   const data=await api('/api/reservation-research');root.replaceChildren();
   if(data.status!=='complete'){root.textContent=data.message;return;}
   const intro=document.createElement('p');intro.textContent=`${data.runs} 場原生 SUMO 同車流比較；改善版保留起步、三秒換道與車身檢查，取消額外接收配額。`;root.append(intro);
   for(const item of data.methods){
    const p=document.createElement('p');p.textContent=`${item.method}：完成 ${item.completed}/${item.requested}；三種子平均停等 ${item.mean_seed_stop_seconds.toFixed(2)} 秒，全需求平均經過 ${item.mean_seed_all_demand_elapsed_seconds.toFixed(2)} 秒。`;root.append(p);
   }
   for(const text of data.findings||[]){const p=document.createElement('p');p.textContent=text;root.append(p);}
   for(const [name,label] of [['paired-commute.png','相同通勤車流與三種子比較'],['bottleneck-ablation.png','分項改善與完成分母'],['heavy-backlog.png','超載完成量及城市外等待']]){
    const figure=document.createElement('figure'),img=document.createElement('img'),caption=document.createElement('figcaption');
    img.src='/api/reservation-figure?name='+name;img.alt=label;img.loading='lazy';img.style.width='100%';img.style.height='auto';caption.textContent=label;figure.append(img,caption);root.append(figure);
   }
   const source=document.createElement('p');source.textContent=`正式來源 ${data.source_hash} · 本機實驗 · 原始場次與城市外等待一併保存。`;root.append(source);
  }catch(error){root.textContent='讀取失敗：'+error.message;}
 }
 document.querySelector('#read-improvement').onclick=refresh;refresh();
}
