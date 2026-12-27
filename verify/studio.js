// Offline geometry and action log. No writes to the captured project.
const studio={mode:'path',chip:stages[0]?.chip,margin:0,show:'both',zoom:false}
const fmt74=n=>n.toFixed(3)
const end74=id=>{
 const p=pins.get(id)
 return p&&owner(p)?owner(p)+'.'+p.padNumber:D.lugs.includes(id)?'G'+(D.lugs.indexOf(id)+1):String(id)
}
const routeName=r=>r.net+' · '+end74(r.a)+' → '+end74(r.b)
const detour=r=>r.direct?r.mm/r.direct:0
const routes74=[...routeEvidence.paths].sort((a,b)=>detour(b)-detour(a))
studio.path=routes74.find(r=>r.pts)||routes74[0]
const routeNote='按同网填充、走线、可识别贴片与普通过孔找候选路径。4 mil 网格绘图，5 mil 对照，换层计一格搜索代价，长度不计孔深。通孔端点止于孔缘附近。栅格近似可能跨过微小间隙，不代表真实电流分布、线宽或导通签核。'
const placeNote='以焊盘外接矩形包络、其他焊盘、过孔和矩形板框初筛。'+(D.bodies78?'已加入同版封装包络与锁定检查。':'缺器件本体与锁定信息。')+'不含禁布区与布线约束。仅比较几何，未重布线、未重算电压或 DRC。'
function pathText(r){
 if(!r.pts)return [r.reason]
 const lines=['4 mil 路径 '+fmt74(r.mm)+' mm · 网格直距 '+fmt74(r.direct)+' mm · '+(r.direct?detour(r).toFixed(2)+' 倍':'重合投影')+' · 5 mil 对照 '+fmt74(r.check_mm)+' mm',
 '换层 '+r.vias.length+' 次 '+r.vias.join('、')+(r.via_agree?'':' · 两档换层路径不同，请人工复核')]
 if(r.neck)lines.push('局部法向铜截面采样最小约 '+fmt74(r.neck.mm)+' mm，中位 '+fmt74(r.neck.median)+' mm。'+(r.neck.mm<r.neck.median?'检查粉色截面附近的铜皮收窄或孔边避让。':''))
 if(r.net===D.ground)lines.push('沿地铜核对槽口与回流过孔。先确认实际旁路器件，再比较就近回流的可行性。')
 else lines.push('对照直线与铜路的偏离处，复核绕行、换层以及邻网间距。')
 if(Math.abs(r.check_mm-r.mm)>Math.max(.5,.1*r.mm))lines.push('两档差异较大，需用更细几何复核。')
 return lines
}
const plan74=()=>currentDecision()
function screenLines74(x,m){
 const screen=placementScreen(D,[{...m,ref:x.ref}])
 return ['零外扩 · '+screen.status,...screen.issues]
}
function planText(p){
 if(p.issues?.length)return ['当前选择未通过预检 · '+p.issues.join('，')]
 if(!studio.chip)return ['缺少试排供电级。']
 const lines=[studio.chip+' · 筛查 '+p.checked+' 个试排组合 · 包络外扩 '+studio.margin+' mm']
 if(p.best){
  lines.push('当前方案 · '+(p.custom78?'自选子集':p.name78)+' · 总位移 '+fmt74(p.best.moves.reduce((s,m)=>s+Math.hypot(m.dx,m.dy),0))+' mm')
  lines.push('当前选择的本级中心距指标合计缩短 '+fmt74(p.best.gain)+' mm。该和不等于铜路缩短量。')
  for(const m of p.best.moves)lines.push(m.ref+'　ΔX '+Number(m.dx.toFixed(6))+'　ΔY '+Number(m.dy.toFixed(6))+' mm')
  for(const v of p.best.changes)lines.push('#'+v.item.id+' '+geoLabel(v.item)+' '+layoutKinds[v.item.kind][0]+'　'+fmt74(v.item.value)+' → '+fmt74(v.after)+' mm')
 }else lines.push('没有满足当前筛选条件的方案。')
 if(p.choices?.length){
  lines.push('同级完整方案对照（勾选子集单独核算）')
  for(const q of p.choices)lines.push(q.name+' · '+q.moves.map(m=>m.ref).join('、')+' · 逐件保守收益 '+fmt74(q.score)+' mm · 直距指标减少 '+fmt74(q.gain)+' mm · 总位移 '+fmt74(q.cost)+' mm')
 }
 if(p.rejected.length)lines.push('被排除的尝试包含　'+p.rejected.join('、'))
 return lines
}
function bypass74(){
 const groups=[]
 for(const x of geoReview.items.filter(v=>v.kind==='input')){
  const paths=x.pairs.map(p=>routes74.find(v=>v.a===p.a.id&&v.b===p.b.id))
  if(!paths.every(r=>r?.pts))continue
  groups.push({x,paths,sum:paths[0].mm+paths[1].mm})
 }
 return groups.sort((a,b)=>a.sum-b.sum)
}
function bypassLine(v){
 return geoLabel(v.x)+' · 输入 '+fmt74(v.paths[0].mm)+' + 地 '+fmt74(v.paths[1].mm)+' = '+fmt74(v.sum)+' mm'
}
function export74(){
 const lines=[D.title,'电之所至 · 综合审查 · 离线快照','',actionContext(),'一、原理图及当前双路工况']
 for(const a of actionList())lines.push('',actionLabels[a.p]+' · '+a.title,a.evidence,...(a.refs||[]).map(partEvidence),...(a.swaps||[]),...draftLines(a),a.step,a.test)
 lines.push('','二、PCB 几何',geoScope,...geoReview.missing)
 for(const x of geoReview.items)lines.push('#'+x.id+' '+geoLabel(x)+' '+layoutKinds[x.kind][0]+' '+fmt74(x.value)+' mm',...geoAdvice(x))
 lines.push('','三、原板铜路 · 包含全部候选地孔，不代表都已选用',routeNote)
 if(routeEvidence.reason)lines.push(routeEvidence.reason)
 for(const v of bypass74())lines.push('候选路径长度和 · '+bypassLine(v))
 if(!routes74.length)lines.push('无可追踪端点。')
 for(const r of routes74)lines.push('',routeName(r),...pathText(r))
 lines.push('','四、当前级试排草案',placeNote,...planText(selectedPlan()),'修改后请重新布线、执行 DRC、重采快照，并核对实装及带载结果。')
 const a=document.createElement('a')
 a.download='VoltReach-combined.txt'
 a.href=URL.createObjectURL(new Blob(['\uFEFF'+lines.join('\r\n')],{type:'text/plain;charset=utf-8'}))
 a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
function openStudio(mode='path',r,chip){
 studio.mode=mode;studio.zoom=false
 if(chip)studio.chip=chip
 if(r)studio.path=r
 const q=studio.path
 near=false;focusPair=null;$('layer').value='0'
 const part=mode==='plan'?studio.chip:q&&pins.has(q.a)?owner(pins.get(q.a)):null
 if(part&&D.parts[part])choose(part,mode==='path'?q.net:null,null,'studio')
 else overlay='studio'
 view(2);$('boardTools').scrollIntoView({block:'start'})
}
function fit74(svg,pts,min=300){
 if(!pts.length)return
 const xs=pts.map(p=>p[0]),ys=pts.map(p=>-p[1])
 const a=Math.min(...xs),b=Math.max(...xs),c=Math.min(...ys),d=Math.max(...ys)
 const span=Math.max(min,(b-a)*.87,(d-c)*1.27)
 svg.setAttribute('viewBox',[(a+b)/2-span*.74,(c+d)/2-span*.5,span*1.48,span].join(' '))
}
function studioDraw(svg,allow){
 const bar=$('geoBar'),detail=$('geoDetail')
 const plan=studio.mode==='plan'
 const button=(t,fn,on)=>{const a=btn(bar,t,fn);a.setAttribute('aria-pressed',String(on));return a}
 button('铜路追踪',()=>openStudio(),!plan)
 button('联合试排',()=>openStudio('plan'),plan)
 btn(bar,'导出综合审查',export74).id='combined74'
 const picker=document.createElement('select')
 picker.id='pick74';picker.setAttribute('aria-label',plan?'联合试排供电级':'铜路端点')
 bar.append(picker)
 $('coverage').textContent=plan?placeNote:routeNote
 $('point').textContent=''
 if(!plan){
  const r=studio.path
  if(!r){text(detail,routeEvidence.reason||'缺可追踪的成对端点。');return}
  routes74.forEach((v,i)=>picker.add(new Option(routeName(v)+(v.pts?'　'+fmt74(v.mm)+' mm':' · 未判定'),i)))
  picker.selectedIndex=routes74.indexOf(r)
  picker.onchange=()=>openStudio('path',routes74[picker.selectedIndex])
  if(routeEvidence.reason)text(detail,routeEvidence.reason)
  for(const msg of pathText(r))text(detail,msg,'div')
  if(!r.pts)return
  const group=bypass74(),selected=group.find(v=>v.paths.includes(r))
  if(selected){
   const peers=group.filter(v=>v.x.chip===selected.x.chip)
   text(detail,'同级输入旁路候选 · 两段几何长度之和，须另核实容量与用途','strong')
   for(const v of peers){
    const line=text(detail,'','div');line.className='mini bypass74'
    text(line,bypassLine(v),'span')
    v.paths.forEach((z,i)=>{const b=btn(line,i?'看地端':'看输入',()=>openStudio('path',z));b.disabled=z===r})
   }
  }
  const g=elem(svg,'g',{'data-copper':'path','pointer-events':'none'})
  const neck=r.neck?.ends
  if(neck)btn(bar,studio.zoom?'完整路径':'放大窄处',()=>{studio.zoom=!studio.zoom;drawBoard()}).id='neck74'
  const visible=p=>allow({layer:p[2]})
  fit74(svg,studio.zoom&&neck?neck:r.pts)
  const pen=+svg.getAttribute('viewBox').split(' ')[2]/230
  const line=(a,b,c,w,attrs={})=>elem(g,'line',{x1:a[0],y1:-a[1],x2:b[0],y2:-b[1],stroke:c,'stroke-width':pen*w,'stroke-linecap':'round',...attrs})
  const first=r.pts[0],last=r.pts.at(-1)
  if(visible(first)&&visible(last))line(first,last,'#ffffff',.42,{'stroke-dasharray':pen*2})
  for(let i=1;i<r.pts.length;i++){
   const a=r.pts[i-1],b=r.pts[i]
   if(a[2]!==b[2])elem(g,'circle',{cx:a[0],cy:-a[1],r:pen*2,fill:'#fff',stroke:'#1d2834','stroke-width':pen*.4,'data-transition':i})
   else if(visible(a))line(a,b,a[2]===1?'#ffbc4e':'#30f8f1',1.25)
  }
  for(const [p,t] of [[first,'A'],[last,'B']])if(visible(p)){
   elem(g,'circle',{cx:p[0],cy:-p[1],r:pen*3.4,fill:'#132432',stroke:'#fff','stroke-width':pen*.45})
   elem(g,'text',{x:p[0],y:-p[1]+pen*1.45,fill:'white','font-size':pen*4.5,'text-anchor':'middle'},t)
  }
  if(neck&&visible(neck[0]))line(...neck,'#fc6aac',1.6,{'data-neck':'1'})
  $('point').textContent='A → B　橙色顶层 · 青色底层 · 白圈换层 · 粉色截面 · 虚线直距。'+(+$('layer').value?'仅显示所选层，数值为整条路径。':'')
  return
 }
 for(const t of stages)picker.add(new Option(t.chip,t.chip))
 picker.value=studio.chip||''
 picker.onchange=()=>openStudio('plan',null,picker.value)
 const margin=text(bar,'外扩 mm ','label'),input=document.createElement('input')
 input.type='number';input.min=0;input.step='any';input.value=studio.margin;input.id='margin74';margin.append(input)
 btn(bar,'重新筛查',()=>{
  if(!Number.isFinite(input.valueAsNumber)||input.valueAsNumber<0){input.setCustomValidity('请填写非负间距');input.reportValidity();return}
  studio.margin=input.valueAsNumber;decision78.clear();picked76.clear();drawBoard()
 })
 input.oninput=()=>{
  input.setCustomValidity('')
  $('combined74').disabled=true
  $('quick78')?.remove()
  detail.replaceChildren()
  text(detail,'外扩值待应用。请点「重新筛查」后再查看和导出。')
  svg.querySelector('[data-plan]')?.remove()
  bar.querySelectorAll('[data-compare]').forEach(b=>b.disabled=true)
  $('point').textContent='待重新筛查'
 }
 if(!stages.length){text(detail,'没有可识别的开关级。');return}
 const q=selectedPlan()
 if(q.choices.length){
  const select=document.createElement('select')
  select.id='quick78';select.setAttribute('aria-label','切换布局方案')
  if(q.custom78)select.add(new Option('自选子集','',true,true))
  q.choices.forEach((v,i)=>select.add(new Option(v.name,i,false,!q.custom78&&v.key===q.key78)))
  select.onchange=()=>{
   if(select.value==='')return
   decision78.set(studio.chip,Number(select.value));picked76.delete(studio.chip);studio.show='both';drawBoard()
  }
  bar.append(select)
 }
 decisionPanel(detail,q)
 planControls(detail,q)
 for(const msg of planText(q))text(detail,msg,'div')
 text(detail,'每级最多 8 件，按 5 个角度、3 档步长搜索，每轮保留至多 12 组继续组合。仅比较局部候选。')
 if(!q.best||q.issues?.length){$('point').textContent=q.issues?.join('，')||'暂无可用方案';return}
 for(const [v,t] of [['old','原板'],['both','叠加'],['new','拟移后']])
  button(t,()=>{studio.show=v;drawBoard()},studio.show===v).dataset.compare=v
 const g=elem(svg,'g',{'data-plan':studio.show,'pointer-events':'none'})
 const coords=[]
 for(const m of q.best.moves){
  const pads=D.pads.filter(p=>owner(p)===m.ref&&allow(p))
  if(!pads.length)continue
  const dx=m.dx/.0254,dy=m.dy/.0254
  const cx=pads.reduce((t,p)=>t+p.x,0)/pads.length,cy=pads.reduce((t,p)=>t+p.y,0)/pads.length
  for(const p of pads){
   coords.push([p.x,p.y],[p.x+dx,p.y+dy])
   for(const before of [true,false]){
    if(before&&studio.show==='new'||!before&&studio.show==='old')continue
    const z=envelope(p,before?null:m),color=before?'#ffc161':'#72ffdf'
    elem(g,'rect',{x:z.l,y:-z.t,width:z.r-z.l,height:z.t-z.b,stroke:color,'stroke-width':2,fill:color,'fill-opacity':.24})
   }
  }
  elem(g,'text',{x:cx,y:-cy,'text-anchor':'middle','font-size':14,'font-weight':700,stroke:'#122d36','stroke-width':4,'paint-order':'stroke',fill:'white'},m.ref)
 }
 fit74(svg,coords,420)
 $('point').textContent=coords.length?'原板焊盘包络为橙色，拟移位置为青色。底图和铜路始终保留原板。':'当前层没有方案焊盘，请切换双层。'
}
