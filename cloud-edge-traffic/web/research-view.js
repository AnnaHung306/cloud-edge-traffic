export function initResearchView(api){
 const target=document.querySelector('#research-data');
 async function refresh(){
  target.textContent='讀取保存的比較結果…';
  try{const data=await api('/api/research');
   if(data.status!=='complete'){target.textContent=data.message||'比較實驗資料尚在收集中。';return;}
   const note=document.createElement('p');note.textContent='歷史版本資料：本區交通停等使用SUMO原生waitingTime，會排除排定停車。完整逐車停等請對照下方「尖離峰與同圖控制比較」；HTTP、CPU及worker吞吐各依原定義保存。';
   const nodes=[note];for(const section of data.answers){const title=document.createElement('h3');title.textContent=section.title;nodes.push(title);for(const text of section.lines){const p=document.createElement('p');p.textContent=text;nodes.push(p);}}
   const p=document.createElement('p');p.textContent=`實驗來源 ${data.source_hash} · ${data.environment} · 遠端雲端數據 ${data.remote_cloud_measured?'已量測':'待部署後量測'}`;nodes.push(p);target.replaceChildren(...nodes);
  }catch(error){target.textContent='讀取失敗：'+error.message;}
 }
 document.querySelector('#read-research').onclick=refresh;
 refresh();
}
