const actionLabels=['工况越限','优先复核','核对与优化','待确认']
let actionFilter=-1
// Choices are draft instructions only, scoped to this document and divider.
const decisions=new Map()
const direction=['待确认','按图纸重选料号','按料号修改图纸']
function draftLines(x){
 const way=decisions.get(x.title)||0
 if(!x.decision)return []
 if(!way)return ['处理方向 · 待确认']
 const result=['处理方向 · '+direction[way]+'（草案）']
 for(const ref of x.refs){
  const v=audit.components[ref]
  result.push(ref+(way===1?' · 重新选型 '+v.catalog+' → '+v.label:' · 修改标注 '+v.label+' → '+v.catalog))
 }
 if(x.index!=null){
  const s=audit.stages[x.index]
  result.push('整组统一后推算 '+volts(way===1?s.label:s.catalog))
 }
 result.push(way===1?'仍需核对新料号的精度、额定值与封装。':'先确认现有料号与实装相符，并核对设计目标。')
 return result
}
function directionControl(card,x){
 const box=text(card,'','div');box.className='actDraft'
 const label=text(box,'处理方向　','label')
 const select=document.createElement('select');label.append(select)
 direction.forEach(t=>select.add(new Option(t,t)))
 select.selectedIndex=decisions.get(x.title)||0
 const preview=text(box,'','div')
 select.onchange=()=>{
  decisions.set(x.title,select.selectedIndex)
  preview.textContent=draftLines(x).slice(1).join('\n')
 }
 select.onchange()
}
function actionList(){
 return reviewActions(D,budgetRows(),$('dRails')?.groundAdvice)
}
function actionSummary(){
 const b=$('actionLead'),list=actionList()
 b.textContent=list.length?'先看 '+list[0].title+'　·　共 '+list.length+' 条建议  →':'查看审查范围  →'
 b.className=list[0]?.p===0?'urgent':''
 b.onclick=()=>{actionFilter=-1;showAudit('actions');$('auditTabs').scrollIntoView({block:'start'})}
}
function actionContext(){
 const q=budgetRows(),g=$('dRails')?.groundNames
 return q?q.map((x,i)=>[D.spec.rails[i].net,g?.[i],x.v+' V',x.a+' A',x.low==null?'未设电压窗':x.low+'–'+x.high+' V',x.cap==null?'未设限流':'上限 '+x.cap+' A'].join(' · ')).join('\n'):'未取得有效双路工况'
}
function partEvidence(r){
 const x=audit.components[r]
 return x?[r,x.model||'未标型号','图纸 '+(x.label||'未知'),'料号 '+(x.catalog||'未知')].join(' · '):r
}
function exportActions(list,context,note){
 const lines=[D.title,'电之所至 · 审查清单',note,context]
 for(const [i,x] of list.entries())lines.push('',(i+1)+'. '+actionLabels[x.p]+' | '+x.title,x.evidence,
  ...(x.refs||[]).map(partEvidence),...x.swaps||[],...draftLines(x),'建议　'+x.step,'复验　'+x.test)
 const a=document.createElement('a')
 a.href=URL.createObjectURL(new Blob(['\uFEFF'+lines.join('\r\n')],{type:'text/plain;charset=utf-8'}))
 a.download='VoltReach-review.txt';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
function drawActions(box){
 const list=actionList(),context=actionContext()
 const note='只读快照 · 反馈为理想推算，双路为独立输入工况。处理方向仅本页暂存，刷新前请导出。不会修改工程。未列出的问题仍需人工审查。'
 const tools=text(box,'','div');tools.className='mini actTools'
 if(!list.some(x=>x.p===actionFilter))actionFilter=-1
 for(const [i,t] of ['全部',...actionLabels].entries()){
  const p=i-1,n=p<0?list.length:list.filter(x=>x.p===p).length
  const b=btn(tools,t+' '+n,()=>{actionFilter=p;auditBody()})
  b.disabled=!n;b.setAttribute('aria-pressed',String(p===actionFilter));b.dataset.group=p
 }
 btn(tools,'导出综合审查',export74)
 btn(tools,'导出全部 TXT',()=>exportActions(list,context,note)).id='exportActions'
 text(box,note).className='hint'
 if(D.spec)text(box,context).className='actContext'
 if(!list.length)text(box,'本轮已覆盖的规则没有触发建议。')
 for(const x of list){
  if(actionFilter>=0&&x.p!==actionFilter)continue
  const card=text(box,'','article');card.className='actCard p'+x.p
  text(card,actionLabels[x.p],'span');text(card,x.title,'strong')
  text(card,x.evidence)
  const row=(label,t)=>{const line=text(card,'','div');line.className='actLine';text(line,label,'b');text(line,t,'div')}
  if(x.swaps?.length)row(x.ports?'对照':'混用推算',x.swaps.join('　/　'))
  row('建议',x.step);row('复验',x.test)
  if(x.decision)directionControl(card,x)
  const links=text(card,'','div');links.className='mini'
  if(x.index!=null)btn(links,'反馈与试算 ↗',()=>{
   feedbackFor(x.index)
   const plan=body.querySelector('.feedbackPlan')
   if(plan){plan.open=true;plan.scrollIntoView({block:'nearest'})}
  })
  if(x.index!=null){
   const item=geoReview.items.find(v=>v.chip===audit.stages[x.index].chip&&v.kind==='gap')
   if(item)btn(links,'定位 FB / SW 净距 ↗',()=>openLayout(item))
  }
  if(x.supply)btn(links,'级联总览 ↗',()=>showAudit('supply'))
  if(x.ports){
   const choice=$('dRails').groundAdvice
   btn(links,'试用接点组合 ↗',()=>{
    if(choice!==$('dRails').groundAdvice){auditBody();return}
    choice.tryPorts();view(3);$('nav').scrollIntoView()
   }).className='tryGround'
  }
  if(x.dual)btn(links,'调整双路工况 ↗',()=>{view(3);$('nav').scrollIntoView()})
  if(x.rail!=null)btn(links,'查看供电与回流 ↗',()=>boardView(x.rail))
  let parts=card
  if(x.refs?.length>3){parts=text(card,'','details');text(parts,'展开位号与证据','summary')}
  for(const r of x.refs||[]){
   const line=text(parts,'','div');line.className='mini actPart'
   text(line,partEvidence(r),'span')
   if(D.page)btn(line,'原理图',()=>go(r,null,1))
   btn(line,'PCB',()=>go(r,null,2))
   link(line,audit.components[r]?.url,'规格 ↗')
  }
 }
}
