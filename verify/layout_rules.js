// Geometric review only. Source XY is mil, display values are mm.
const layoutKinds={
 gap:['FB / SW 净距','最小值','沿青色 FB 检查与橙色 SW 最近的边。优先让反馈线远离开关铜，核对参考地连续性。','重算同层净距，并检查焊盘、过孔、跨层耦合及 DRC。'],
 input:['输入旁路','最大值','比较 VIN 与地两端。优先缩短较长的一侧，同时为另一端保留直接连接。先确认哪颗承担高频旁路。','核对两端实际铜路、地过孔与旁路电容规格。'],
 boot:['自举电容','最大值','对齐 BOOT 和 PH 两端，尝试旋转或靠近芯片，避免只缩短 BOOT 端。','按手册检查自举回路两段走线和 SW 铜范围。'],
 fb:['反馈电阻','最大值','把分压结点靠近 FB 脚，取样端与反馈地避开开关回流。','复测 FB 支路长度及与 SW 的实际间距。'],
 loop:['换流端点跨度','最大值','先确认整流方向和实际换流器件，再靠拢最远一对端点，检查旁路与整流器件朝向。','沿实际铜路确认去回路径和换层位置，复核发热与 DRC。']
}
function layoutCheck(d){
 const pads=new Map(),dupes=new Set(),items=[],missing=[]
 for(const p of d.pads){
  if(pads.has(p.id))dupes.add(p.id)
  pads.set(p.id,p)
 }
 const point=(id,ref,net)=>{
  const p=pads.get(id)
  return p&&!dupes.has(id)&&d.owners[id]===ref&&net&&p.net===net&&[1,2,12].includes(p.layer)&&
   Number.isFinite(p.x)&&Number.isFinite(p.y)?{...p,ref}:null
 }
 const pair=(a,b,label)=>({a,b,label,mm:Math.hypot(a.x-b.x,a.y-b.y)*.0254})
 const valid=p=>Array.isArray(p)&&p.length===2&&p.every(Number.isFinite)
 for(const s of d.review.stages){
  const chip=s.chip,stages=d.stages.filter(t=>t.chip===chip)
  const skip=t=>missing.push(chip+' · '+t)
  if(stages.length!==1){skip('供电级不唯一');continue}
  const t=stages[0]
  const add=(kind,ref,pairs,extra={})=>{
   const main=pairs.reduce((a,b)=>a.mm>=b.mm?a:b)
   const points=extra.points||pairs.flatMap(x=>[x.a,x.b])
   const layers=[...new Set(points.map(p=>p.layer).filter(l=>l!==12))]
   items.push({id:items.length+1,chip,kind,ref,pairs,main,points,layers,value:main.mm,...extra})
  }
  const g=s.spacing
  if(s.fb&&t.switch&&s.fb!==t.switch&&g&&[1,2].includes(g.layer)&&valid(g.p)&&valid(g.q)&&Number.isFinite(g.mm)&&g.mm>=0){
   const end=([x,y],net)=>({x,y,net,layer:g.layer})
   const measure=pair(end(g.p,s.fb),end(g.q,t.switch),'最近边')
   if(Math.abs(measure.mm-g.mm)<1e-5)add('gap','',[measure],{sources:[g.fb_kind,g.sw_kind]})
   else skip('铜边端点与距离不符')
  }else skip(g?.reason||'无可比的同层 FB / SW 铜边')
  const ds=s.distances||[]
  for(const x of s.skipped_distances||[])skip(x.ref+' '+x.tag+' 焊盘不唯一或缺失')
  for(const [kind,tags] of [['input',['VIN 旁路','地回路']],['boot',['自举 BOOT','自举 PH']],['fb',['反馈 FB']]]){
   const refs=new Set(ds.filter(v=>tags.includes(v.tag)).map(v=>v.ref))
   for(const ref of refs){
    const pairs=[]
    for(const tag of tags){
     const found=ds.filter(v=>v.tag===tag&&v.ref===ref)
     if(found.length!==1)continue
     const v=found[0],a=point(v.a,chip,v.net),b=point(v.b,ref,v.net)
     if(a&&b&&a.id!==b.id)pairs.push(pair(a,b,tag))
    }
    if(pairs.length===tags.length)add(kind,ref,pairs)
    else skip(ref+' '+layoutKinds[kind][0]+' 端点不完整')
   }
  }
  const groups=(d.loops||[]).filter(x=>x.chip===chip)
  if(groups.length!==1||!groups[0].choices.length){skip('缺换流候选');continue}
  const group=groups[0]
  if(group.diodes?.length>1){skip('多个整流候选，不合并估算跨度');continue}
  for(const ch of group.choices){
   const points=ch.terms.map(z=>z.ids.length===1?point(z.ids[0],z.ref,z.net):null)
   if(points.length<4||points.some(p=>!p)||new Set(points.map(p=>p.id)).size!==points.length){
    skip(ch.cap+' 换流端点缺失、重复或不唯一');continue
   }
   const links=points.flatMap((a,i)=>points.slice(i+1).map(b=>pair(a,b,a.ref+'.'+a.padNumber+' ↔ '+b.ref+'.'+b.padNumber)))
   add('loop',ch.cap,[links.reduce((a,b)=>a.mm>=b.mm?a:b)],{points,caution:group.reason})
  }
 }
 // A shared rail can expose many bulk capacitors. Compare candidates without calling every distant one a failure.
 for(const item of items){
  const group=items.filter(x=>x.chip===item.chip&&x.kind===item.kind)
  if(['input','loop'].includes(item.kind)&&group.length>1){
   const best=group.reduce((a,b)=>a.value<=b.value?a:b)
   item.best={ref:best.ref,value:best.value,id:best.id}
  }
 }
 return {items,missing:[...new Set(missing)]}
}
function layoutDelta(x,limit){
 if(!Number.isFinite(limit)||limit<=0)return null
 return (x.kind==='gap'?1:-1)*(x.value-limit)
}
function layoutMove(x,dx,dy){
 if(!['input','boot','fb'].includes(x.kind)||![dx,dy].every(v=>Number.isFinite(v)&&Math.abs(v)<=1000))return null
 return x.pairs.map(({a,b,label})=>{
  const m={...b,x:b.x+dx/.0254,y:b.y+dy/.0254}
  return {a,b:m,label,mm:Math.hypot(m.x-a.x,m.y-a.y)*.0254}
 })
}
// A small displacement toward the measured pin(s), not a footprint placement solution.
function layoutHint(x){
 if(!['input','boot','fb'].includes(x.kind))return null
 let dx=0,dy=0
 for(const p of x.pairs){
  if(p.mm<1e-6)return null
  dx+=(p.a.x-p.b.x)*.0254/p.mm
  dy+=(p.a.y-p.b.y)*.0254/p.mm
 }
 const norm=Math.hypot(dx,dy)
 if(norm<1e-6)return null
 const step=Math.min(.5,...x.pairs.map(p=>p.mm/3))
 for(let i=0;i<10;i++){
  const scale=step/norm/2**i
  const v=[dx,dy].map(n=>+((n*scale).toFixed(4)))
  if(Math.hypot(...v)>.5){const j=Math.abs(v[0])>Math.abs(v[1])?0:1;v[j]=+(v[j]-Math.sign(v[j])*.0001).toFixed(4)}
  const pairs=layoutMove(x,...v)
  if(pairs.every((p,j)=>p.mm<x.pairs[j].mm-.0005))return v
 }
 return null
}
function layoutRelated(items,move){
 const src=items.find(x=>x.id===move.id)
 if(!src?.ref)return []
 return items.filter(v=>v.id!==src.id&&v.points.some(p=>p.ref===src.ref)).map(v=>{
  const shift=p=>p.ref===src.ref?{x:p.x+move.dx/.0254,y:p.y+move.dy/.0254}:p
  const ps=v.points.map(shift)
  const pairs=v.kind==='loop'?ps.flatMap((a,i)=>ps.slice(i+1).map(b=>[a,b])):v.pairs.map(p=>[shift(p.a),shift(p.b)])
  const after=Math.max(...pairs.map(([a,b])=>Math.hypot(a.x-b.x,a.y-b.y)*.0254))
  return {item:v,after}
 })
}

// Non-binding triage compares like measures only, at displayed resolution.
function layoutPriority(items,limits){
 const picks=[]
 for(const kind of Object.keys(layoutKinds)){
  const group=items.filter(v=>v.kind===kind)
  if(limits.has(kind)){
   picks.push(...group.filter(v=>layoutDelta(v,limits.get(kind))< -1e-8))
   continue
  }
  const candidates=group.filter(v=>!v.best||v.id===v.best.id)
  const extreme=(kind==='gap'?Math.min:Math.max)(...candidates.map(v=>v.value))
  picks.push(...candidates.filter(v=>v.value.toFixed(3)===extreme.toFixed(3)))
 }
 return picks.sort((a,b)=>Number(limits.has(b.kind))-Number(limits.has(a.kind)))
}
if(typeof module!=='undefined'&&module.exports)module.exports={layoutCheck,layoutDelta,layoutMove,layoutKinds,layoutHint,layoutRelated,layoutPriority}
