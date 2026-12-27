// Purely local draft. No file or session path goes into the exported JSON.
const picked76=new Map()
function selectedPlan(){
 const p=plan74()
 if(!p.best)return p
 const options=p.best.moves.map(m=>({ref:m.ref,dx:Math.round(m.dx/.00254)/10,dy:Math.round(m.dy/.00254)/10}))
 const picks=picked76.get(studio.chip)
 const moves=options.filter(v=>!picks||picks.has(v.ref))
 const mm=moves.map(v=>({ref:v.ref,dx:v.dx*.0254,dy:v.dy*.0254}))
 const changes=placementChanges(geoReview.items,mm)
 const screen=placementScreen(D,mm,studio.margin)
 const issues=moves.length?screen.issues.slice():['至少勾选一个器件']
 const risk=decisionRisk(geoReview.items,mm)
 if(risk)issues.push(risk)
 if(!boardKey76)issues.push("快照缺少唯一图元标识，只能查看")
 if(moves.some(v=>Math.hypot(v.dx,v.dy)>20||!(v.dx||v.dy)||!/^[RC]\d+$/.test(v.ref)))issues.push('仅支持有效双焊盘 R/C 位移，最大 20 mil')
 if(changes.some(v=>v.gain< -1e-6))issues.push('所选组合使关联距离增加')
 const gain=changes.filter(v=>v.item.chip===studio.chip&&v.item.kind!=='loop'&&(!v.item.best||v.item.best.id===v.item.id)).reduce((a,v)=>a+v.gain,0)
 const draft={schema:'voltreach/placement-1',board:boardKey76,moves:Object.fromEntries(moves.map(v=>[v.ref,[v.dx,v.dy]])),margin:studio.margin/.0254,keepouts:[]}
 return {...p,options,draft,issues,key78:p.best.key,name78:p.best.name,custom78:moves.length!==options.length,best:moves.length?{moves:mm,changes,screen,gain}:null}
}
function planControls(detail,p){
 if(!p.options)return
 const controls=text(detail,'','div');controls.className='mini edit76'
 text(controls,'选择要改的器件','b')
 for(const opt of p.options){
  const lab=text(controls,'','label'),box=document.createElement('input')
  box.type='checkbox';box.checked=Object.hasOwn(p.draft.moves,opt.ref)
  box.dataset.pick=opt.ref;lab.append(box);text(lab,' '+opt.ref,'span')
  box.onchange=()=>{
   const refs=new Set(Object.keys(p.draft.moves))
   if(box.checked)refs.add(opt.ref);else refs.delete(opt.ref)
   picked76.set(studio.chip,refs);drawBoard()
  }
 }
 const b=btn(controls,'导出副本计划',()=>{
  if(p.issues.length)return
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([JSON.stringify(p.draft,null,2)],{type:'application/json'}))
  a.download='VoltReach-plan.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
 })
 b.id='download76';b.disabled=!!p.issues.length
 text(detail,p.issues.length?p.issues.join('，'):'位移按 0.1 mil 网格取整。导出后在桌面端「副本修改与恢复」载入本地工程和计划，再核对封装与位移。页面不写板。')
}
