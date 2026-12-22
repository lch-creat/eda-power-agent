// Pure nominal divider model. No EDA access, part selection or inferred voltage from net names.
// ROHM Short Form Catalog 2024, Standard Nominal Resistance Values, E24.
function adjacentE24(ohm){
 const e24=[10,11,12,13,15,16,18,20,22,24,27,30,33,36,39,43,47,51,56,62,68,75,82,91]
 const decade=Math.floor(Math.log10(ohm))-1
 const candidates=[-1,0,1].flatMap(n=>e24.map(x=>Number(x+'e'+(decade+n)))).filter(x=>x>0&&Number.isFinite(x))
 const index=candidates.findIndex(x=>x>=ohm)
 if(index<0)return []
 return candidates.slice(Math.max(0,index-1),index+(candidates[index]===ohm?2:1))
}
function feedbackPlan(s,components,target,values,tolerance){
 const refs=[...s.upper,...s.lower],v=s.source.vref
 const valid=x=>Number.isFinite(x)&&x>0
 if(!valid(target)||!valid(v)||target<=v)throw Error('目标电压必须高于参考电压 '+v+' V。')
 if(!Number.isFinite(tolerance)||tolerance<0||tolerance>=100)throw Error('电阻公差应在 0% 至 100% 之间，不含 100%。')
 if(!refs.every(r=>valid(components[r].catalog_si)&&valid(values[r])))throw Error('每颗电阻都需要有效的正阻值。')
 const sum=(arm,map)=>arm.reduce((x,r)=>x+map[r],0)
 const initial=Object.fromEntries(refs.map(r=>[r,components[r].catalog_si]))
 function calc(map){
  const hi=sum(s.upper,map),lo=sum(s.lower,map),ratio=hi/lo,f=tolerance/100
  const volts=v*(1+ratio),low=v*(1+ratio*(1-f)/(1+f)),high=v*(1+ratio*(1+f)/(1-f))
  const current_uA=v/lo*1e6
  if(![hi,lo,ratio,volts,low,high,current_uA].every(valid))throw Error('数值超出计算范围。')
  return {hi,lo,volts,low,high,current_uA,error_mV:(volts-target)*1000}
 }
 const before=calc(initial),after=calc(values),ratio=target/v-1
 const edits=refs.filter(r=>values[r]!==initial[r]).map(ref=>({ref,from_ohm:initial[ref],to_ohm:values[ref]}))
 const single=[]
 for(const r of refs){
  const upper=s.upper.includes(r),arm=upper?s.upper:s.lower
  const ohm=(upper?before.lo*ratio:before.hi/ratio)-sum(arm.filter(x=>x!==r),initial)
  if(!valid(ohm)||Math.abs(ohm-initial[r])<1e-10*initial[r])continue
  const candidate=Number(ohm.toPrecision(9))
  const standard=adjacentE24(candidate).map(x=>{
   const preview=calc({...initial,[r]:x})
   return {ohm:x,volts:preview.volts,error_mV:preview.error_mV}
  })
  single.push({ref:r,ohm:candidate,volts:calc({...initial,[r]:candidate}).volts,standard})
 }
 return {target,tolerance,before,after,edits,single}
}
if(typeof module!=='undefined'&&module.exports)module.exports={feedbackPlan}
