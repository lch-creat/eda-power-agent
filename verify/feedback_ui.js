const simulations=new Map()
function feedbackUI(node,s,t){
 const box=text(node,'','details');box.className='feedbackPlan'
 text(box,'修改预览 · 对比阻值与输出电压','summary')
 if(!s.catalog||!s.label){
  text(box,'缺少完整的图纸或料号阻值。请先核对反馈电阻，暂不生成方案。')
  return
 }
 const refs=[...s.upper.slice().reverse(),...s.lower],parts=audit.components
 const baseline=()=>Object.fromEntries(refs.map(r=>[r,parts[r].catalog_si]))
 const fresh=()=>({target:String(+s.label.volts.toPrecision(12)),tolerance:'0',values:baseline(),open:false})
 if(!simulations.has(s))simulations.set(s,fresh())
 const state=simulations.get(s)
 box.open=state.open
 box.ontoggle=()=>{if(box.isConnected)state.open=box.open}
 const fmt=x=>String(+x.toPrecision(8))
 text(box,'以料号阻值为起点。目标默认取图纸分压推算，可手动修改。仅预览，不改工程或双路工况。').className='hint'
 const inputs=text(box,'','div');inputs.className='planInputs'
 function field(parent,label,value,id,oninput){
  const wrap=text(parent,label,'label'),input=document.createElement('input')
  input.type='number';input.step='any';input.value=value;input.id=id
  wrap.append(input);input.oninput=()=>{oninput(input);refresh()}
  return input
 }
 const target=field(inputs,'目标输出 / V',state.target,'fpTarget',e=>state.target=e.value)
 const tolerance=field(inputs,'统一电阻公差 / %',state.tolerance,'fpTol',e=>state.tolerance=e.value)
 const controls=text(box,'','div');controls.className='mini'
 const fields=new Map()
 function replace(map){
  state.values=map
  for(const [r,input] of fields)input.value=map[r]/1000
  refresh()
 }
 btn(controls,'按图纸恢复全部阻值',()=>replace(Object.fromEntries(refs.map(r=>[r,parts[r].label_si]))))
 btn(controls,'重置为料号阻值',()=>{const clean=fresh();target.value=state.target=clean.target;tolerance.value=state.tolerance=clean.tolerance;replace(clean.values)})
 const edit=text(box,'','div');edit.className='planInputs'
 for(const r of refs){
  const role=s.upper.includes(r)?'上臂':'下臂'
  fields.set(r,field(edit,r+' · '+role+' / kΩ',state.values[r]==null?'':state.values[r]/1000,'fp'+r,e=>state.values[r]=Number.isFinite(e.valueAsNumber)?e.valueAsNumber*1000:null))
 }
 const result=text(box,'','div');result.id='fpResults';result.setAttribute('aria-live','polite')
 const choices=text(box,'','div');choices.className='mini';choices.id='fpChoices'
 const footer=text(box,'','div');footer.className='mini'
 const download=btn(footer,'导出当前试算清单',()=>{
  if(!plan)return
  const lines=['电之所至 · 反馈试算（未改工程）',D.title+' / '+s.chip+' / '+t.output,s.model+' · '+s.source.note,s.source.url||'自填配置，须按手册复核',
   '参考电压 '+s.source.vref+' V，目标 '+plan.target+' V，统一电阻公差 ±'+plan.tolerance+'%',
   ...refs.map(r=>[r,s.upper.includes(r)?'上臂':'下臂',parts[r].model,'料号 '+parts[r].catalog_si+' Ω','试算 '+state.values[r]+' Ω'].join('  ')),
   result.innerText,'仅计电阻公差。未验证参考电压偏差、稳压条件、实际料号或实物。']
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['\ufeff'+lines.join('\r\n')],{type:'text/plain;charset=utf-8'}))
  a.download='VoltReach-'+s.chip.replace(/[^a-z0-9_-]/ig,'_')+'-preview.txt';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000)
 })
 let plan
 function refresh(){
  result.replaceChildren();choices.replaceChildren();plan=null;download.disabled=true
  try{plan=feedbackPlan(s,parts,target.valueAsNumber,state.values,tolerance.valueAsNumber)}
  catch(e){text(result,e.message).className='note';return}
  const {before,after,edits,single}=plan
  const pair=text(result,'','div');pair.className='resultPair'
  for(const [name,v] of [['料号基线',before],['试算后',after]]){
   const cell=text(pair,'','div');text(cell,name,'div');text(cell,fmt(v.volts)+' V','strong')
   text(cell,'分压电流 '+fmt(v.current_uA)+' µA','small')
  }
  const delta=Math.abs(after.error_mV)<1e-7?0:after.error_mV
  text(result,'距目标 '+(delta>0?'+':'')+fmt(delta)+' mV　·　'+(plan.tolerance?'仅计电阻公差 '+fmt(after.low)+' 至 '+fmt(after.high)+' V':'标称试算，未计公差'))
  text(result,edits.length?edits.map(x=>x.ref+'　'+fmt(x.from_ohm/1000)+' → '+fmt(x.to_ohm/1000)+' kΩ').join('　 /　 '):'尚未更改阻值。')
  text(choices,'只换一颗 · 每次从料号基线重新计算','strong')
  if(!single.length)text(choices,'基线已接近目标，或没有可用的正阻值解。')
  else for(const x of single)btn(choices,x.ref+' 换为 '+fmt(x.ohm/1000)+' kΩ',()=>replace({...baseline(),[x.ref]:x.ohm}))
  if(single.length){
   const options=text(choices,'','div');options.id='fpE24'
   text(options,'相邻 E24 标称值 · 点击查看取整后的效果','strong')
   for(const x of single){
    const line=text(options,'','div')
    text(line,x.ref+'　','b')
    for(const y of x.standard){
     const delta=Math.abs(y.error_mV)<1e-7?0:y.error_mV
     const label=fmt(y.ohm/1000)+' kΩ · '+fmt(y.volts)+' V（'+(delta>0?'+':'')+Number(delta.toFixed(3))+' mV）'
     const button=btn(line,label,()=>replace({...baseline(),[x.ref]:y.ohm}))
     if(edits.length===1&&state.values[x.ref]===y.ohm)button.style.background='#cdf3e9'
    }
   }
  }
  text(choices,'以上为理论阻值和标准标称值，未匹配在售料号。公差由你设定，还需核对参考电压误差、输入范围、分压电流与环路要求。').className='hint'
  download.disabled=false
 }
 refresh()
}
