// Session-only filters, engineering targets and preview. Never write to snapshot objects.
const geoReview=layoutCheck(D)
const geoUI={kind:'priority',chip:'',id:0,limits:new Map(),preview:null,only:false}
const geoFmt=n=>n.toFixed(3)
const geoLimit=x=>layoutDelta(x,geoUI.limits.get(x.kind))
const geoHit=x=>geoLimit(x)!=null&&geoLimit(x)<-1e-8
const geoLabel=x=>x.chip+(x.ref?' / '+x.ref:'')
const geoColor=x=>geoHit(x)?'#ff817a':'#ffcf72'
function geoAdvice(x){
 const s=layoutKinds[x.kind],delta=geoLimit(x)
 const context=x.kind==='gap'?'同层 '+x.sources.join(' / ')+'。':x.kind==='loop'?'最远端点 '+x.main.label+'。'+x.caution+'。':
  x.pairs.map(p=>p.label+' '+geoFmt(p.mm)+' mm').join('，')+'。'
 const candidate=x.best?'同级候选中 '+x.best.ref+' 的几何指标最小（'+geoFmt(x.best.value)+' mm）。电气用途仍需核实。':''
 const diagnosis=delta==null?'未设目标，仅供比较。':s[1]+'目标 '+geoUI.limits.get(x.kind)+' mm，'+(geoHit(x)?'超出目标范围 ':'目标余量 ')+geoFmt(Math.abs(delta))+' mm。'
 const step=x.kind==='gap'||x.kind==='loop'?'':x.pairs.length>1?'较长侧为 '+x.main.label+'。':''
 const hint=layoutHint(x)
 const trial=hint?' 可试排 '+x.ref+'，ΔX '+hint[0]+'、ΔY '+hint[1]+' mm，检查其他关联级。':''
 return [context+diagnosis,step+candidate+s[2]+trial,s[3]]
}
const geoScope='虚线是测量线。旁路、自举取两端中心距中较长的一侧，反馈取中心距，换流取候选端点最大直线跨度。均不代表实际线长、回路面积或 EMI。净距仅比较已采集的同层走线与填充轮廓，不含焊盘及过孔。'
function geoRelated(m){
 return layoutRelated(geoReview.items,m).map(({item,after})=>
  '关联 #'+item.id+' '+item.chip+' '+layoutKinds[item.kind][0]+' '+geoFmt(item.value)+' → '+geoFmt(after)+' mm'+(after>item.value+1e-6?' ↑ 变长':''))
}
function geoExport(){
 const lines=[D.title,'布局复核 · 单位 mm · 全部测量项',geoScope,'目标为用户自设，非厂规。平移只预览当前选项，不改板。']
 lines.push('全板优先复核编号 '+(layoutPriority(geoReview.items,geoUI.limits).map(x=>x.id).join('、')||'无')+'。未设目标时为同类相对极值。')
 for(const x of geoReview.items){
  lines.push('', '#'+x.id+' '+geoLabel(x)+' '+layoutKinds[x.kind][0]+' '+geoFmt(x.value)+' mm',...geoAdvice(x))
  for(const p of x.points)lines.push([p.id?p.ref+'.'+p.padNumber:p.net,'层 '+p.layer,'X '+geoFmt(p.x*.0254),'Y '+geoFmt(p.y*.0254)].join('  '))
  const m=geoUI.preview
  if(x.id===m?.id)lines.push('虚拟平移 ΔX '+m.dx+' ΔY '+m.dy+' mm，未核对本体和布线。',...screenLines74(x,m),...m.pairs.map(p=>p.label+' → '+geoFmt(p.mm)+' mm'),...geoRelated(m))
 }
 if(geoReview.missing.length)lines.push('','未判定',...geoReview.missing)
 const a=document.createElement('a')
 a.download='VoltReach-layout.txt'
 a.href=URL.createObjectURL(new Blob(['\uFEFF'+lines.join('\r\n')],{type:'text/plain;charset=utf-8'}))
 a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
function openLayout(x){
 if(x){geoUI.kind=x.kind;geoUI.chip=x.chip;geoUI.only=false}
 geoUI.id=x?.id||0;geoUI.preview=null
 if(!x){geoUI.chip='';geoUI.kind='priority';geoUI.only=false}
 if(x){
  near=false;focusPair=null;$('layer').value='0'
  geoFocus(x.id);view(2);$('nav').scrollIntoView({block:'start'})
 }else boardView('layout')
}
function geoFocus(id){
 geoUI.id=id;geoUI.preview=null
 const item=geoReview.items.find(x=>x.id===id)
 if(item&&D.parts[item.chip])choose(item.chip,item.main.a.net,null,true)
 else drawBoard()
 $('geoBar').scrollIntoView({block:'nearest'})
}
function geoRender(svg,allow){
 const bar=$('geoBar'),list=$('pinIssues'),panel=$('geoDetail')
 const u=geoUI,k=u.kind,items=geoReview.items
 const priority=k==='priority'
 const scope=items.filter(v=>(!u.chip||v.chip===u.chip)&&v.points.every(allow))
 const all=priority?layoutPriority(scope,u.limits):items.filter(x=>x.kind===k&&(!u.chip||x.chip===u.chip))
 const visible=all.filter(x=>x.points.every(allow)&&(!u.only||geoHit(x)))
 if(!priority)visible.sort((a,b)=>k==='gap'?a.value-b.value:b.value-a.value)
 const x=visible.find(v=>v.id===u.id)
 if(!x){u.id=0;u.preview=null}
 const select=(label,opts,val,on)=>{
  const a=document.createElement('select');a.setAttribute('aria-label',label)
  for(const [key,t] of opts)a.add(new Option(t,key))
  a.value=val;a.onchange=()=>{on(a.value);geoFocus(0)};bar.append(a)
 }
 select('布局类别',[['priority','优先看 · 跨类别'],...Object.entries(layoutKinds).map(([j,[t]])=>[j,t+' · '+items.filter(v=>v.kind===j).length])],k,v=>{u.kind=v;u.only=false})
 select('供电级',[['','全部供电级'],...Array.from(new Set(items.map(x=>x.chip)),v=>[v,v])],u.chip,v=>u.chip=v)
 if(!priority){
 const lab=text(bar,layoutKinds[k][1]+' / mm ','label')
 const field=document.createElement('input');field.type='number';field.id='geoTarget';field.min='0';field.step='any'
 field.placeholder='未设';field.value=u.limits.get(k)??'';lab.append(field)
 const apply=()=>{
  if(!field.value&&!field.validity.badInput){u.limits.delete(k);u.only=false}
  else if(!(field.valueAsNumber>0&&Number.isFinite(field.valueAsNumber))){field.setCustomValidity('请填正数或清空目标');field.reportValidity();return}
  else u.limits.set(k,field.valueAsNumber)
  geoFocus(0)
 }
 field.oninput=()=>field.setCustomValidity('')
 field.onkeydown=e=>{if(e.key==='Enter')apply()}
 btn(bar,'应用目标',apply).id='geoApply'
 const filter=btn(bar,'仅超目标 '+all.filter(geoHit).length,()=>{u.only=!u.only;geoFocus(0)})
 filter.disabled=!u.limits.has(k);filter.setAttribute('aria-pressed',String(u.only))
 }else{
  btn(bar,'清除全部目标',()=>{u.limits.clear();geoFocus(0)}).disabled=!u.limits.size
 }
 btn(bar,'导出布局 TXT',geoExport).id='geoExport'
 const visibleHits=visible.filter(geoHit).length
 $('point').textContent='当前显示 '+visible.length+' / '+all.length+' 项 · '+(u.limits.has(k)?visibleHits+' 项超出自设目标（红色）':'未设目标，黄色编号仅为测量点')+'。点编号放大。'
 $('coverage').textContent=geoScope+' 切层仅显示端点齐全的项目。目标按类别暂存，清空后应用可取消。'
 if(priority){
  $('point').textContent='当前范围优先复核 '+visible.length+' 项 · 红色为超自设目标，黄色为同类相对极值。'
  text(panel,'未设目标时先看最小净距和各类最长距离，旁路与换流先取每级最紧凑的候选。已设目标的类别只列超目标项。点击编号定位，切换类别可设置目标。')
 }
 if(!visible.length)text(panel,priority?'当前范围无可显示的优先项，请检查铜层、类别与未判定项。':all.length?'当前层或筛选下没有完整测量项，请切换双层或取消筛选。':'本类别暂无可定位证据，请核对供电级、引脚和铜层采集。')
 if(geoReview.missing.length){
  const details=text(list,'','details')
  text(details,'未判定 · '+geoReview.missing.length+' 项','summary')
  for(const m of geoReview.missing)text(details,m,'div')
 }
 for(const v of visible){
  const b=btn(list,'',()=>geoFocus(v.id))
  b.dataset.measure=v.id;b.classList.toggle('geoHit',geoHit(v));b.setAttribute('aria-pressed',String(x===v))
  text(b,v.id,'b');text(b,geoLabel(v)+' · '+(priority?layoutKinds[v.kind][0]+' ':'')+geoFmt(v.value)+' mm'+(v.best?.id===v.id?' · 同级最小':''),'span')
 }
 if(!x){geoMarks(svg,visible);return}
 const head=text(panel,'','div');head.className='mini'
 text(head,'#'+x.id+'　'+geoLabel(x)+' · '+layoutKinds[x.kind][0]+' '+geoFmt(x.value)+' mm','strong')
 const index=visible.indexOf(x)
 for(const [name,step] of [['上一项',-1],['下一项',1]])btn(head,name,()=>geoFocus(visible[(index+step+visible.length)%visible.length].id)).disabled=visible.length<2
 btn(head,'全部标记',()=>geoFocus(0))
 if(D.page)btn(head,'原理图 ↗',()=>go(x.ref||x.chip,null,1))
 if(x.best&&x.best.id!==x.id)btn(head,'看同级最小 '+x.best.ref,()=>{u.kind=x.kind;u.only=false;$('layer').value='0';geoFocus(x.best.id)})
 for(const pair of x.pairs){
  const route=routes74.find(r=>r.a===pair.a.id&&r.b===pair.b.id)
  if(route)btn(head,'追踪 '+pair.label,()=>openStudio('path',route))
 }
 btn(head,'联合试排 ↗',()=>openStudio('plan',null,x.chip))
 geoAdvice(x).forEach((v,i)=>{const line=text(panel,'','div');text(line,['依据　','建议　','复验　'][i],'b');text(line,v,'span')})
 if(['input','boot','fb'].includes(x.kind))geoMoveForm(panel,x)
 geoPaint(svg,x,allow)
}
function geoMoveForm(panel,x){
 const controls=text(panel,'','div');controls.className='mini'
 text(controls,'试排 '+x.ref+' / mm','b')
 const fields=['dx','dy'].map((key,i)=>{
  const wrap=text(controls,i?'ΔY ↑ ':'ΔX → ','label')
  const a=document.createElement('input');a.type='number';a.step='any';a.id='geo'+key
  a.value=geoUI.preview?.[key]??0;wrap.append(a);return a
 })
 const out=text(panel,'','div');out.className='geoChange'
 const hint=layoutHint(x)
 if(hint)btn(controls,'试用缩短方向',()=>{
  fields.forEach((a,i)=>a.value=hint[i])
  $('geoTry').click()
 }).id='geoHint'
 btn(controls,'预览平移',()=>{
  const [dx,dy]=fields.map(a=>a.valueAsNumber),pairs=layoutMove(x,dx,dy)
  geoUI.preview=pairs?{id:x.id,dx,dy,pairs}:null
  drawBoard()
  if(!pairs)$('geoDetail').querySelector('.geoChange').textContent='请输入有效位移（每轴 ±1000 mm 以内）。未保留旧预览。'
 }).id='geoTry'
 btn(controls,'还原',()=>geoFocus(x.id))
 const m=geoUI.preview
 out.textContent=(m?m.pairs.map((p,i)=>p.label+' '+geoFmt(x.pairs[i].mm)+' → '+geoFmt(p.mm)+' mm'+(p.mm>x.pairs[i].mm+1e-8?' ↑ 变长':'')).join('　')+'。紫色为虚拟端点。':'')+'试用方向仅取小步平移（≤ 0.5 mm），仅做包络初筛。'
 if(m){
  const screen=placementScreen(D,[{...m,ref:x.ref}])
  text(panel,'零外扩 · '+screen.status+'　'+screen.issues.join('、')).className=screen.issues.length?'geoWarning':''
  text(panel,placeNote).className='hint'
  const related=geoRelated(m)
  if(related.length){
   text(panel,'同一器件还影响以下已识别测量项','strong')
   for(const msg of related)text(panel,msg,'div').className=msg.endsWith('变长')?'geoWarning':''
  }
 }
}
