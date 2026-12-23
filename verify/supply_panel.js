// Direct, named-net relationships only. No inferred switch position.
function drawSupply(box){
 const graph=D.supply
 if(!graph){text(box,'当前快照未提供级联关系。');return}
 const nodes=graph.nodes
 const intro=text(box,'同名网络直接相连才计入级联。第 1 级仅表示未识别出上游。开关、二极管和电源切换的工作状态需要另行核实。')
 intro.className='hint'
 function selectNode(n,net=n.output){
  choose(n.chip,net)
  Array.from(body.querySelectorAll('[data-supply]')).find(x=>x.dataset.supply===n.chip)?.scrollIntoView({block:'nearest'})
 }
 const locate=(n,key,net)=>{
  const list=pinGroup(n.chip,n[key]);const p=list.length===1?list[0]:null
  if(p){hit(p);near=true;drawBoard()}
  else go(n.chip,net,2)
 }
 let last=-1
 for(const n of nodes){
  if(n.depth!==last){
   last=n.depth
   text(box,last?'第 '+last+' 级':'级次待核实','h3')
  }
  const card=text(box,'','section')
  card.className='supplyCard'
  card.dataset.supply=n.chip
  card.classList.toggle('picked',ref===n.chip)
  const row=text(card,'','div');row.className='tools'
  btn(row,n.source,()=>selectNode(n,n.source))
  text(row,'→','span')
  btn(row,n.chip+' · '+n.kind,()=>selectNode(n)).className='on'
  text(row,'→','span')
  btn(row,n.output,()=>selectNode(n))
  text(row,n.origin,'small')
  const nav=text(card,'','div');nav.className='mini'
  for(const [key,title] of [['upstream','上游'],['downstream','下游']]){
   for(const id of n[key])btn(nav,title+' '+id,()=>selectNode(nodes.find(x=>x.chip===id)))
  }
  if(D.page)btn(nav,'看原图',()=>go(n.chip,n.output,1))
  if(n.kind==='LDO'){
   text(card,'输入 '+n.vin+' 脚　输出 '+n.out+' 脚　地 '+n.gnd+' 脚'+(n.nominal?' · 标称 '+n.nominal+' V':'')+'。下方试算需另填工况。')
   for(const [k,label,net] of [['vin','输入',n.source],['out','输出',n.output],['gnd','参考地',D.ground]])
    if(pinGroup(n.chip,n[k]).length>1){
     for(const p of pinGroup(n.chip,n[k]))btn(nav,label+'焊盘 · '+p.id,()=>hit(p))
    }else btn(nav,label+'焊盘',()=>locate(n,k,net))
   const caps=text(card,'','div');caps.className='mini'
   for(const [k,label] of [['cin','输入侧'],['cout','输出侧']])
    for(const r of n[k])btn(caps,label+' '+r,()=>go(r,k==='cin'?n.source:n.output,2))
   text(card,n.note,'small');link(card,n.url,' 手册 ↗')
  }else{
   btn(nav,'看开关节点 '+n.switch,()=>go(n.chip,n.switch,2))
   btn(nav,'看电感 '+n.coil,()=>go(n.coil,n.switch,2))
   if(D.page)btn(nav,'核对反馈',()=>{selectNode(n);showAudit('feedback')})
  }
  stageTools(card,n)
  for(const warning of n.issues)text(card,warning,'div').className='note'
 }
 const quick=text(box,'','div')
 quick.className='supplyCard'
 text(quick,'独立 LDO 试算 · 不关联板上器件','strong')
 ldoCard(quick,{chip:null})
 if(!nodes.length)text(box,'没有可展示的转换级。仍可按位号和网络查板。')
 const pending=[...graph.pending,...D.unresolved.map(x=>({chip:x.coil,reason:x.reason}))]
 if(pending.length||graph.unknown.length){
  text(box,'待核实的器件','h3')
  const list=text(box,'','div');list.className='mini'
  for(const x of pending)btn(list,x.chip+' · '+x.reason,()=>go(x.chip,null,2))
  for(const x of graph.unknown)btn(list,x.chip+' · 连接多个带对地电容的网络 '+x.nets.join('、'),()=>go(x.chip,null,2))
  if(graph.unknown.length)text(box,'这些器件也可能是负载。请先查型号和功能脚，确认属于稳压器后再补充芯片参数。','small')
 }
}
