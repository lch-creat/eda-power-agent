// Offline review. Facts are kept separate from proposed scenarios.
function reviewActions(d,trial,ground){
 const items=[],used=new Set(),c=d.review.components,nodes=d.supply.nodes
 const f=x=>Number(x.toFixed(6)).toString()
 const add=(p,title,evidence,step,test,extra={})=>items.push({p,title,evidence,step,test,...extra})
 if(!d.page)add(3,'缺少同版原理图','反馈和标值未核对。','补采当前板对应的原理图。','确认版本与引脚映射后重新生成报告。')
 else{
  d.review.stages.forEach((s,index)=>{
   const refs=[...s.upper||[],...s.lower||[]],diff=refs.filter(r=>c[r]?.state==='mismatch')
   const next=nodes.find(n=>n.chip===s.chip)?.downstream||[]
   const a=s.catalog?.volts,b=s.label?.volts
   if(![a,b].every(v=>Number.isFinite(v)&&v>0)){
    add(3,s.chip+' · 反馈待核实',s.state||'分压数据不全','核对 FB 引脚、参考电压和两臂阻值，不按网名猜电压。','补齐资料后重新比较两套标值。',{index,refs:[s.chip]})
    return
   }
   if(!diff.length&&!s.changed)return
   diff.forEach(r=>used.add(r))
   const change=Math.abs(a-b)>1e-8
   const swaps=[]
   let bias=''
   if(diff.length&&s.source?.vref>0&&b>s.source.vref&&refs.every(r=>c[r]?.catalog_si>0&&c[r]?.label_si>0)){
    const initial=Object.fromEntries(refs.map(r=>[r,c[r].catalog_si]))
    const both=feedbackPlan(s,c,b,Object.fromEntries(refs.map(r=>[r,c[r].label_si])),0)
    bias='分压电流估算 '+f(both.before.current_uA)+' → '+f(both.after.current_uA)+' µA（料号 → 图纸）。'
    if(diff.length>1)for(const r of diff){
     const plan=feedbackPlan(s,c,b,{...initial,[r]:c[r].label_si},0)
     swaps.push('仅换 '+r+' → '+f(plan.after.volts)+' V')
    }
   }
   add(change?1:2,s.chip+' · '+(change?'反馈输出不一致':'阻值不同，分压比相同'),
    '按料号 '+f(a)+' V，按图纸 '+f(b)+' V。'+(next.length?'下游候选 '+next.join('、')+'。':'')+
    (change?'两种推算相差 '+f(Math.abs(a-b))+' V。':'单换一颗可能改变分压比。')+bias+(s.source?.custom?'参考电压为手动输入。':''),
    '先确认目标与实装。若按图纸，整组核对并重选不符的料号。若按料号，修正图纸标值。不要混用两套参数。',
    '按实装和公差复算，限流上电核对空载与带载输出。'+(next.length?'同时检查下游输入范围。':''),
    {refs:diff,index,decision:diff.length>0,swaps,fan:next.length})
  })
  for(const x of Object.values(c)){
   if(x.state==='mismatch'&&!used.has(x.ref))add(2,x.ref+' · 标值不一致','图纸 '+x.label+'，料号 '+x.catalog+'。',
    '查实装或采购记录。保留设计值时重选料号，保留实装时同步改图。','复核位号、规格、封装和 BOM。',{refs:[x.ref],decision:true})
  }
  const unknown=Object.values(c).filter(x=>x.state==='unknown').map(x=>x.ref)
  if(unknown.length)add(3,'规格待查 · '+unknown.length+' 项','现有资料不足以比对标值。','按位号补充完整型号与规格。','逐项核对 BOM 和实装。',{refs:unknown})
 }
 for(const n of nodes)if(n.issues?.length)add(3,n.chip+' · 拓扑待核实',n.issues.join('、'),
  '沿 '+n.source+' → '+n.output+' 对照原图引脚与器件方向。','确认供电方向后再判断级联影响。',{refs:[n.chip],supply:true})
 if(!d.spec)add(3,'未绑定负载工况','未执行双路电压审查。','绑定源端、负载和回流端点。','填入实际工作范围后重新试算。')
 else if(!trial)add(3,'双路输入待修正','当前输入无效，旧试算已失效。','检查电流、源电压和上下限。','待端电压重新计算后返回。',{dual:true})
 else{
  const names=d.spec.rails.map(r=>r.net),active=trial.filter(q=>q.a>0)
  if(!active.length)add(3,'两路均关断','无带载结果。','设置实际负载电流。','复核开启后的端电压。',{dual:true})
  trial.forEach((q,i)=>{
   if(!q.a)return
   const name=names[i],info={rail:i,dual:true},band=q.band
   const cap=q.cap!=null&&q.a>q.cap,low=q.low!=null&&q.terminal<q.low-1e-10,high=q.high!=null&&q.terminal>q.high+1e-10
   if(cap)add(0,name+' · 超出电流上限',f(q.a)+' A > '+f(q.cap)+' A。',
    '至少减少 '+f(q.a-q.cap)+' A 才满足该电流限制。换地孔无法消除过流。','重新检查两路电压及源端总电流。',info)
   if(low||high){
    const limit=low?q.low:q.high
    let step=low?'检查正向供电与回流的压降，复核源端下限。':'先复核源电压和反馈设定，不靠增加负载消除过压。'
    if(low&&active.every(x=>x.low!=null)&&band?.feasible&&band.hi>0&&band.hi<q.a-1e-10&&q.terminal>0)
     step+=' 另一支路不变时，中心模型的电流上界约 '+f(band.hi)+' A，需减约 '+f(q.a-band.hi)+' A。边界没有预留裕量。'
    add(0,name+' · '+(low?'欠压':'过压'),f(q.terminal)+' V，相对'+(low?'下':'上')+'限 '+f(limit)+' V 差 '+f(Math.abs(limit-q.terminal)*1000)+' mV。'+(q.terminal<=0?'已超出模型范围。':''),
     step,'同时复算两路，检查九次复算的最小余量，再实测负载端。',info)
   }
   if(q.low==null||q.cap==null)add(3,name+' · 补充约束', [q.low==null?'允许电压窗':'',q.cap==null?'电流上限':''].filter(Boolean).join('、')+'未填。',
    '按负载规格和供电能力填写。预设仅供演示。','重新检查两路最小余量和电流。',info)
  })
  if(ground&&active.length&&active.every(q=>q.low!=null&&(q.cap==null||q.a<=q.cap))&&ground.after>=0&&ground.after>ground.before+1e-6){
   add(ground.before<0?1:2,'回流接点 · 可增加余量',
    '九次复算最小余量 '+f(ground.before)+' → '+f(ground.after)+' mV，增加 '+f(ground.after-ground.before)+' mV。',
    '同一工况试用 '+ground.from+' → '+ground.to+'。'+(ground.missing?'未填的电流限制未计入。':''),
    '确认地孔可接入，复核实际回流路径和两路负载端电压。',{dual:true,ports:true,swaps:ground.volts.map((v,i)=>trial[i].a?names[i]+' 中心值 '+f(trial[i].terminal)+' → '+f(v)+' V':names[i]+' 关断')})
  }
 }
 return items.sort((a,b)=>a.p-b.p||(b.fan||0)-(a.fan||0))
}
if(typeof module!=='undefined'&&module.exports)module.exports={reviewActions}
