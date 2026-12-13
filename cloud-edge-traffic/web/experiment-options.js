export function syncExperimentOptions(){
 const field=name=>document.querySelector(`[name="${name}"]`);
 const city=field('network').value==='city24',profile=field('demand_profile').value;
 for(const name of ['demand_profile','control_location','scheduling','lane_recovery','safety_profile','demand_plan'])field(name).disabled=!city;
 field('receiving_policy').disabled=!city||field('mode').value!=='reservation';
 field('reservation_policy').disabled=!city||field('mode').value!=='reservation';
 field('traffic_pattern').disabled=city&&profile!=='legacy';
 field('flow_case').disabled=city;
 field('coverage_mix').disabled=!city||field('demand_plan').value==='arterial_city';
 if(city)field('flow_case').value='mixed';
 document.querySelector('#demand-scope').textContent=city&&profile!=='legacy'
  ?field('demand_plan').value==='arterial_city'?'本配置採固定幹道起終點，地圖藍線作為參考；要依地圖選點產生車輛，請選「原均勻混合需求」。幹道車流限於大中路口，社區背景最多96輛；集中車潮沿用正常900秒背景需求，歷史20%選項停用。':'此時段模型依住宅、工作區及幹道產生起終點；地圖藍線為參考，旅程需求選項適用於原均勻模型。'
  :'原均勻模型依旅程需求選項使用地圖起終點；城市時段模型可另外選擇尖離峰或回堵壓力。';
}
export function deploymentLabel(frame,defaultUrl,remote=false){
 const city=frame?.city,url=city?.cloud_url||defaultUrl;
 if(!city)return `${remote?'預設遠端城市雲':'預設本機城市雲'} · ${url} · ${frame?.mode?'四口比較設定':'等待本場遙測'}`;
 const role=city?.control_location==='cloud'?'路口控制在城市雲':'路口控制在路側';
 return `${remote?'遠端城市雲':'本機城市雲'} · ${url} · ${role}`;
}
