// Decode recorded native protected phases; use the recorded post-update name at transitions.
export function recordedSignals(junction,meta){
 if(Array.isArray(junction.signals)&&junction.signals.length)return {source:'native-record',signals:junction.signals};
 const id=junction.intersection_id,count=meta.profiles?.[id];
 const names=count===3?['東西直行／右轉','東西保護左轉','南北直行／右轉','南北保護左轉']:['西側進口全行向','東側進口全行向','南側進口全行向','北側進口全行向'];
 const phase=names.indexOf(junction.phase_name);
 if(phase<0||!['green','yellow','all-red'].includes(junction.stage))return {source:'not-recorded',signals:[]};
 const [x,y]=meta.points[id],signals=[];
 for(const rule of meta.movements.filter(m=>m.junction===id)){
  const point=meta.points[rule.incoming.split('_')[0]],dx=point[0]-x,dy=point[1]-y;
  const group=count===3?(Math.abs(dx)>Math.abs(dy)?0:2)+(rule.turn==='l'?1:0):(dx<0?0:dx>0?1:dy<0?2:3);
  const state=group!==phase||junction.stage==='all-red'?'r':junction.stage==='yellow'?'y':'G';
  for(const lane of rule.lanes)signals.push({lane:`${rule.incoming}_${lane}`,outgoing:rule.outgoing,state});
 }
 return {source:'recorded-phase-reconstruction',signals};
}
