// Read-only views of the active report. Never infer a route from terminal coordinates.
let overlay=null
const budgetRows=()=>$('dRails')?.stageBudget
const voltageIssue=q=>q?.a>0&&q.low!=null&&(q.terminal<q.low-1e-10||q.terminal>q.high+1e-10)
const currentIssue=q=>q?.cap!=null&&q.a>q.cap
const boundRail=n=>!D.spec||n.depth==null?-1:D.spec.rails.findIndex(r=>r.net===n.output&&stages.some(t=>
 t.chip===n.chip&&t.positive.includes(r.positive)&&t.references.includes(r.reference)))
const cardText=q=>!q?'工况未核实':!q.a?'负载关断':q.terminal<=0?'超出模型范围':q.terminal.toFixed(5)+' V · '+q.a+' A'
function feedbackFor(i){
 select(i);showAudit('feedback');view(0)
 $('auditTabs').scrollIntoView({block:'nearest'})
}
function drawHome(){
 actionSummary()
 const box=$('overview'),rows=budgetRows()
 box.replaceChildren()
 const metric=(title,value,desc,cls,fn)=>{
  const b=btn(box,'',fn);b.className=cls
  text(b,title,'span');text(b,value,'b');text(b,desc,'small')
 }
 const nodes=D.supply.nodes
 metric('供电级候选',nodes.length,refs.length+' 个器件 · 看级联关系','',()=>showAudit('supply'))
 metric('反馈输出差异',D.page?changed.length:'—',D.page?'按图纸与料号分别推算':'未读取同版原理图',changed.length?'amber':'',()=>{
  if(changed.length)feedbackFor(audit.stages.indexOf(changed[0]));else showAudit('feedback')
 })
 metric('料号标值差异',D.page?mismatch.length:'—',D.page?'在 PCB 上定位 ↗':'需要同版原理图',mismatch.length?'amber':'',()=>mismatch.length?boardView('issues'):showAudit('values'))
 const violations=rows?.filter(q=>voltageIssue(q)||currentIssue(q))||[]
 const on=rows?.filter(q=>q.a>0)||[]
 const unverified=on.some(q=>q.low==null||q.terminal<=0)
 metric('负载试算',!D.spec?'—':!rows?'无效':violations.length?violations.length+' 路越限':!on.length?'关断':unverified?'待核':'窗内',
 !D.spec?'尚未配置双路工况':!rows?'请修正试算输入':violations.length?'检查电压窗或电流上限':!on.length?'两路均无负载':unverified?'补齐电压窗或复核工况':'仅按已填约束 · 非实测',
 violations.length?'alarm':unverified?'amber':'',()=>view(3))
 const tree=$('flowTree');tree.replaceChildren()
 const byRef=new Map(nodes.map(n=>[n.chip,n]))
 const roots=new Map()
 for(const n of nodes)if(n.depth===1){
  if(!roots.has(n.source))roots.set(n.source,[])
  roots.get(n.source).push(n)
 }
 function branch(parent,n){
  const wrap=text(parent,'','div');wrap.className='flowBranch'
  const el=text(wrap,'','div');el.dataset.chip=n.chip;el.className='flowNode'
  el.classList.toggle('picked',n.chip===ref&&!activePad)
  const chip=btn(el,n.chip,()=>choose(n.chip,n.output))
  text(chip,n.kind==='Boost'?'升压':n.kind==='Buck'?'降压':'LDO','i').className=n.kind.toLowerCase()
  btn(el,n.output,()=>go(n.chip,n.output,2)).className='outNet'
  const i=boundRail(n),q=rows?.[i]
  if(i>=0)text(el,cardText(q),'small').classList.toggle('alert',!!(voltageIssue(q)||currentIssue(q)))
  const s=audit.stages.find(x=>x.chip===n.chip)
  if(s?.changed)btn(el,'核对反馈阻值 ↗',()=>feedbackFor(audit.stages.indexOf(s))).className='flag'
  else if(i<0)text(el,n.origin,'small')
  if(n.downstream.length){
   const kids=text(wrap,'','div');kids.className='flowChildren'
   for(const id of n.downstream){const next=byRef.get(id);if(next?.depth===n.depth+1)branch(kids,next)}
  }
 }
 const size=group=>group.reduce((sum,node)=>sum+node.downstream.length,0)
 for(const [source,first] of [...roots].sort((a,b)=>size(b[1])-size(a[1]))){
  const row=text(tree,'','div');row.className='flowRow'
  text(row,source,'div').className='flowSource'
  const kids=text(row,'','div');kids.className='flowChildren'
  first.forEach(n=>branch(kids,n))
 }
 if(!roots.size)text(tree,'暂无可确定级次的转换路径，请查看级联总览或按网络查板。')
 const loose=nodes.filter(n=>n.depth==null)
 if(loose.length)text(tree,'未排级 · '+loose.map(n=>n.chip).join('、')+'。请核对闭环或多源。').className='note'
 const detail=$('flowDetail');detail.replaceChildren()
 const n=activePad&&!owner(activePad)?null:byRef.get(ref)
 if(activePad&&!owner(activePad)){
  text(detail,'独立焊盘 · '+shown(activePad.id),'span')
  btn(detail,'定位 PCB',()=>hit(activePad))
  return
 }
 text(detail,n?n.chip+'  ·  '+n.source+' → '+n.output:'当前选择 · '+ref,'span')
 if(D.page)btn(detail,'查看原图',()=>go(ref,rail,1))
 btn(detail,'定位 PCB',()=>go(ref,rail,2))
 if(n?.switch)btn(detail,'查换流端点',()=>{showAudit('supply');body.querySelector('.picked')?.scrollIntoView({block:'nearest'})})
}
function endpoints(i){
 const r=D.spec.rails[i]
 return [r.positive,r.out,names[$('dG'+i).selectedIndex],r.reference]
}
function boardView(key){
 near=false;focusPair=null;loopView=null;activePad=null;$('layer').value='0'
 if(typeof key==='number')choose(owner(pins.get(endpoints(key)[0]))||ref,D.spec.rails[key].net)
 else choose(ref,rail)
 overlay=key;view(2)
 $('nav').scrollIntoView({block:'start'})
}
function updateBoardTools(){
 const tools=$('boardTools')
 tools.replaceChildren()
 function toggle(key,label,cls=''){
  const b=btn(tools,label,()=>key==='layout'?openLayout():key==='studio'?openStudio():boardView(key))
  b.className=cls;b.classList.toggle('on',overlay===key);b.setAttribute('aria-pressed',String(overlay===key))
 }
 toggle(null,'单网查看')
 toggle('issues','审查标记','risk')
 toggle('layout','布局审查')
 toggle('studio','铜路与试排')
 D.spec?.rails.forEach((r,i)=>toggle(i,r.net+' 供电与回流'))
}
function drawLegs(){
 const box=$('powerStrip')
 box.replaceChildren()
 if(!D.spec)return
 D.spec.rails.forEach((r,i)=>{
  const q=budgetRows()?.[i],card=text(box,'','section')
  card.className='railCard';card.dataset.rail=i
  const head=text(card,'','div');head.className='railHead'
  text(head,r.net,'strong')
  btn(head,'对照 PCB ↗',()=>boardView(i))
  const ids=endpoints(i)
  const traceTools=text(card,'','div');traceTools.className='mini'
  for(const [a,b,label] of [[0,1,'追踪正线'],[3,2,'追踪回流']]){
   const route=routes74.find(p=>p.a===ids[a]&&p.b===ids[b])
   if(route)btn(traceTools,label,()=>openStudio('path',route))
  }
  const leg=(a,b,msg,back)=>{
   const row=text(card,'','div');row.className='railLeg'+(back?' back':'')
   const end=j=>{
    const p=pins.get(ids[j])
    const b=btn(row,owner(p)?padName(p):short(p.id),()=>{target=i;hit(p);backToLoop.hidden=false})
    b.title=coord(p);b.dataset.endpoint=p.id
   }
   end(a);text(row,msg,'span');end(b)
  }
  const active=q?.a>0
  const f=active?q.forward:null,g=active?q.band.rows[i].ground:null
  leg(0,1,'正线 '+(active?f.toFixed(3)+' mV':'—')+' →',false)
  leg(3,2,'← 地端 '+(active?g.toFixed(3)+' mV':'—'),true)
  const line=text(card,'','div');line.className='railEq'
  line.textContent=active&&q.terminal>0?q.v+' V − ('+f.toFixed(3)+' + '+g.toFixed(3)+') mV = '+q.terminal.toFixed(6)+' V':cardText(q)
  if(voltageIssue(q)||currentIssue(q)){line.classList.add('alarm');line.textContent+=' · '+[voltageIssue(q)?'电压越限':'',currentIssue(q)?'电流超限':''].filter(Boolean).join(' / ')}
 })
}
function annotateBoard(svg,allow){
 const list=$('pinIssues')
 list.replaceChildren()
 if(overlay===null)return
 const marks=[]
 const add=(p,label,shade,desc,action)=>{
  if(!p||!allow(p))return
  marks.push({p,label,shade,desc,action})
 }
 if(overlay==='issues'){
  const affected=new Set(changed.flatMap(s=>[...s.upper,...s.lower]))
  for(const x of [...mismatch].sort((a,b)=>Number(affected.has(b.ref))-Number(affected.has(a.ref)))){
   const pts=D.pads.filter(p=>owner(p)===x.ref&&allow(p))
   if(!pts.length)continue
   const center={x:pts.reduce((a,p)=>a+p.x,0)/pts.length,y:pts.reduce((a,p)=>a+p.y,0)/pts.length,layer:pts[0].layer}
   add(center,x.ref,'#ffd18b',x.ref+' · '+(affected.has(x.ref)?'反馈 · ':'')+x.label+' / '+x.catalog,()=>go(x.ref,null,2))
  }
  D.spec?.rails.forEach((r,i)=>{
   const q=budgetRows()?.[i]
   if(voltageIssue(q)||currentIssue(q))add(pins.get(r.out),r.net,'#ff9184',r.net+' · 工况越限',()=>view(3))
  })
  $('point').textContent='本层 '+marks.length+' 处 · 橙色为图纸 / 料号标值差异，红色为试算越限。点击编号查看。'
  $('coverage').textContent=(D.page?'仅核对已收录的标称值，需结合 BOM 和实物确认。':'缺少同版原图，未核对标值。')+(!D.spec?'未加载工况。':!budgetRows()?'工况输入无效。':'未填的约束不参与判定。')
 }else{
  const i=overlay,r=D.spec.rails[i],q=budgetRows()?.[i]
  endpoints(i).forEach((id,k)=>{
   const p=pins.get(id)
   add(p,String(k+1),k<2?'#ffbc69':'#6ee2ed',['源端正极','负载正端','负载地孔','源端参考地'][k]+' · '+padName(p),()=>hit(p))
  })
  $('point').textContent=r.net+' · 橙色正向供电，青色地回流 · '+cardText(q)
  $('coverage').textContent='按当前层显示同网铜形，端点按回路顺序编号。颜色不表示电流大小或唯一路径。'+(D.regions?'':'未提供填充轮廓。')
  btn(list,'返回双路工况',()=>{target=i;view(3)})
 }
 const used=[]
 for(const [i,m] of marks.entries()){
  const id=overlay==='issues'?String(i+1):m.label
  const b=btn(list,'',m.action);text(b,id,'b');text(b,m.desc,'span')
  const x=m.p.x,y=-m.p.y,r=unit*2.05
  let u=x,v=y
  for(let k=0;k<160;k++){
   const a=k*2.4-.7,d=overlay==='issues'?r*(1.8+1.05*Math.sqrt(k)):r*1.2*Math.sqrt(k)
   u=Math.min(x0+w+r,Math.max(x0-r,x+d*Math.cos(a)))
   v=Math.min(y0+h+r,Math.max(y0-r,y+d*Math.sin(a)))
   if(used.every(([px,py])=>Math.hypot(u-px,v-py)>2.25*r))break
  }
  used.push([u,v])
  const group=elem(svg,'g',{'data-mark':id})
  elem(group,'line',{x1:x,y1:y,x2:u,y2:v,stroke:m.shade,'stroke-width':unit*.3})
  if(overlay==='issues')elem(group,'circle',{cx:x,cy:y,r:r*.38,fill:m.shade,stroke:'#102e40','stroke-width':unit*.15})
  elem(group,'circle',{cx:u,cy:v,r,fill:m.shade,stroke:'#102e40','stroke-width':unit*.24})
  elem(group,'text',{x:u,y:v,'text-anchor':'middle','dominant-baseline':'central','font-size':r*(id.length>1?.95:1.24),'font-weight':700,fill:'#102e40'},id)
  click(group,m.desc,m.action)
 }
}

// Zoom/pan is local to the report. A selection or layer redraw establishes a new frame.
function viewportTools(id){
 const svg=$(id),bar=text(svg.parentNode,'','div')
 bar.className='viewportBar'
 svg.before(bar)
 svg.setAttribute('tabindex','0')
 svg.setAttribute('aria-label',id==='board'?'PCB 画布':'原理图画布')
 let base,applied='',drag=null,suppress=false
 const current=()=>svg.getAttribute('viewBox').split(/[ ,]+/).map(Number)
 function sync(){
  bar.hidden=svg.hasAttribute('hidden')||!svg.hasAttribute('viewBox')
  if(bar.hidden)return
  if(applied!==svg.getAttribute('viewBox')){
   base=current();applied=svg.getAttribute('viewBox');label.textContent='100%'
  }
 }
 function apply(x,y,w,h){
  const [a,b,c,d]=base
  const bound=(v,low,high)=>Math.max(low,Math.min(high,v))
  applied=[bound(x,a,a+c-w),bound(y,b,b+d-h),w,h].join(' ')
  svg.setAttribute('viewBox',applied)
  label.textContent=Math.round(100*c/w)+'%'
 }
 function scale(f,event){
  sync()
  if(bar.hidden)return
  const [x,y,w,h]=current(),p=event?new DOMPoint(event.clientX,event.clientY).matrixTransform(svg.getScreenCTM().inverse()):{x:x+w/2,y:y+h/2}
  const k=Math.max(base[2]/16,Math.min(base[2],w/f))/w
  apply(p.x-(p.x-x)*k,p.y-(p.y-y)*k,w*k,h*k)
 }
 btn(bar,'−',()=>scale(.67)).setAttribute('aria-label','缩小视图')
 const label=text(bar,'100%','span')
 btn(bar,'＋',()=>scale(1.5)).setAttribute('aria-label','放大视图')
 btn(bar,'复位视图',()=>{sync();if(!bar.hidden)apply(...base)})
 text(bar,'放大后拖动画布 · Ctrl + 滚轮缩放','small')
 new MutationObserver(sync).observe(svg,{attributes:true,attributeFilter:['viewBox','hidden']})
 svg.addEventListener('wheel',e=>{if(e.ctrlKey){e.preventDefault();scale(e.deltaY<0?1.3:1/1.3,e)}},{passive:false})
 svg.addEventListener('pointerdown',e=>{
  suppress=false;sync()
  if(e.button!==0||bar.hidden||!e.isPrimary||current()[2]>=base[2])return
  drag={id:e.pointerId,x:e.clientX,y:e.clientY,frame:current(),factor:svg.getScreenCTM().a}
 })
 svg.addEventListener('pointermove',e=>{
  if(!drag||drag.id!==e.pointerId||!(e.buttons&1))return
  const dx=e.clientX-drag.x,dy=e.clientY-drag.y
  if(Math.hypot(dx,dy)<5&&!suppress)return
  suppress=true
  if(!svg.hasPointerCapture(e.pointerId))svg.setPointerCapture(e.pointerId)
  const [x,y,w,h]=drag.frame
  apply(x-dx/drag.factor,y-dy/drag.factor,w,h)
 })
 for(const name of ['pointerup','pointercancel','lostpointercapture'])svg.addEventListener(name,()=>{drag=null})
 svg.addEventListener('click',e=>{if(suppress&&e.detail){e.stopPropagation();suppress=false}},true)
 svg.addEventListener('keydown',e=>{
  if(e.target!==svg)return
  if(e.key==='+'||e.key==='=')scale(1.5)
  else if(e.key==='-')scale(.67)
  else if(e.key==='0'){sync();apply(...base)}
  else{
   const d={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowDown:[0,1],ArrowUp:[0,-1]}[e.key]
   if(!d)return
   const [x,y,w,h]=current()
   apply(x+d[0]*w*.15,y+d[1]*h*.15,w,h)
  }
  e.preventDefault()
 })
 sync()
}
for(const id of ['sheet','board'])viewportTools(id)
