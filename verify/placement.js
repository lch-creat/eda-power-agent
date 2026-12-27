// Pad-envelope screen in mil. A free envelope never certifies package clearance.
function envelope(p,move){
 const [kind,w,h]=p.pad||[]
 if(!['OVAL','RECT','ELLIPSE'].includes(kind)||![w,h].every(v=>Number.isFinite(v)&&v>0)||!Number.isFinite(p.rotation)||![1,2,12].includes(p.layer))return null
 const a=p.rotation*Math.PI/180,c=Math.abs(Math.cos(a)),s=Math.abs(Math.sin(a))
 const hole=p.hole?Math.max(...(Array.isArray(p.hole)?p.hole.slice(1):[p.hole])):0
 const rx=Math.max(c*w+s*h,hole)/2,ry=Math.max(s*w+c*h,hole)/2
 const x=p.x+(move?.dx||0)/.0254,y=p.y+(move?.dy||0)/.0254
 if(![rx,ry,x,y].every(Number.isFinite))return null
 return {l:x-rx,r:x+rx,b:y-ry,t:y+ry,z:p.layer,id:p.id}
}
function placementScreen(d,moves,clearance=0){
 const issues=new Set(),boxes=[],refs=new Set(moves.map(m=>m.ref)),viaBoxes=[]
 const unknown=why=>({issues:[why],status:'未判定',boxes:[]})
 if(!moves.length||refs.size!==moves.length||moves.some(m=>!m.ref||![m.dx,m.dy].every(Number.isFinite))||!Number.isFinite(clearance)||clearance<0)return unknown('位移或间距无效')
 const frames=d.polylines.filter(p=>p.layer===11).map(p=>p.polygon)
 let f=frames[0]
 if(f?.length===11&&f[2]==='L'){
  const v=f.slice(0,2).concat(f.slice(3))
  const xs=v.filter((_,i)=>i%2===0),ys=v.filter((_,i)=>i%2)
  if(v.every(Number.isFinite)&&xs[0]===xs[4]&&ys[0]===ys[4]&&new Set(xs).size===2&&new Set(ys).size===2&&
     new Set(xs.map((x,i)=>[x,ys[i]].join(','))).size===4&&xs.slice(1).every((x,i)=>x===xs[i]||ys[i+1]===ys[i]))
   f=['R',Math.min(...xs),Math.max(...ys),Math.max(...xs)-Math.min(...xs),Math.max(...ys)-Math.min(...ys),0]
 }
 if(frames.length!==1||f?.[0]!=='R'||f[5]!==0||![...f.slice(1,5),f[6]??0].every(Number.isFinite))return unknown('板框不是单一可读矩形')
 const [,x,y,w,h,,r=0]=f
 if(Math.min(w,h)<=0||r<0||2*r>Math.min(w,h))return unknown('板框尺寸异常')
 const gap=clearance/.0254
 const inside=(a,b)=>a>=x&&a<=x+w&&b<=y&&b>=y-h&&Math.hypot(Math.max(0,x+r-a,a-x-w+r),Math.max(0,y-h+r-b,b-y+r))<=r+1e-8
 const byRef=new Map(moves.map(m=>[m.ref,m]))
 for(const p of d.pads){
  const ref=d.owners[p.id],box=envelope(p,byRef.get(ref))
  if(!box)return unknown('缺少焊盘几何 '+p.id)
  boxes.push({...box,ref})
 }
 for(const p of d.vias){
  if(![p.diameter,p.x,p.y].every(Number.isFinite)||p.diameter<=0)return unknown('缺少过孔几何')
  const a=p.diameter/2
  viaBoxes.push({id:p.id,l:p.x-a,r:p.x+a,t:p.y+a,b:p.y-a,z:12})
 }
 // A verified trial optionally supplies layer-48 body boxes.
 for(const [ref,part] of Object.entries(d.bodies78||{})){
  const [l,b,r,t]=part.box,m=byRef.get(ref)
  if(m&&part.lock!==false)return unknown(ref+' 已锁定')
  const dx=(m?.dx||0)/.0254,dy=(m?.dy||0)/.0254
  boxes.push({ref,l:l+dx,b:b+dy,r:r+dx,t:t+dy,z:1,body:true})
 }
 const hulls=[]
 for(const ref of refs){
  const own=boxes.filter(p=>p.ref===ref)
  if(!own.length||own.some(p=>p.z===12||p.z!==own[0].z))return unknown('缺少单面贴片数据 '+ref)
  // Span the component's own pads so intrusions between them are included.
  const l=Math.min(...own.map(p=>p.l))-gap,b=Math.min(...own.map(p=>p.b))-gap
  const t=Math.max(...own.map(p=>p.t))+gap,right=Math.max(...own.map(p=>p.r))+gap
  if(![l,right].every(a=>[b,t].every(v=>inside(a,v))))issues.add(ref+' 越过板框或边距')
  for(const v of hulls)if(own[0].z===v.z&&v.l<=right&&v.r>=l&&v.b<=t&&v.t>=b)issues.add(ref+' 与 '+v.ref+' 的试排包络相交')
  hulls.push({l:l+gap,r:right-gap,b:b+gap,t:t-gap,z:own[0].z,ref})
  for(const p of [...boxes,...viaBoxes]){
   if(p.ref===ref||p.z!==12&&p.z!==own[0].z)continue
   if(p.l<=right&&p.r>=l&&p.t>=b&&p.b<=t)issues.add(ref+' 靠近或重叠 '+(p.ref||p.id))
  }
 }
 return {status:issues.size?'需避让':'未见包络冲突',issues:[...issues],boxes:boxes.filter(p=>!p.body&&refs.has(p.ref))}
}
function placementChanges(items,moves){
 const offsets=new Map(moves.map(m=>[m.ref,m])),out=[]
 for(const item of items){
  if(!item.points.some(p=>offsets.has(p.ref)))continue
  const moved=p=>{
   const m=offsets.get(p.ref)
   return m?{...p,x:p.x+m.dx/.0254,y:p.y+m.dy/.0254}:p
  }
  const ps=item.points.map(moved)
  const pairs=item.kind==='loop'?ps.flatMap((a,i)=>ps.slice(i+1).map(b=>[a,b])):item.pairs.map(v=>[moved(v.a),moved(v.b)])
  const after=Math.max(...pairs.map(([a,b])=>Math.hypot(a.x-b.x,a.y-b.y)*.0254))
  out.push({item,after,gain:item.value-after})
 }
 return out
}
function placementPlans(d,items,chip,clearance){
 const group=items.filter(x=>x.chip===chip&&(!x.best||x.best.id===x.id))
 const pool=[],rejected=new Set()
 let checked=0
 for(const x of group){
  const hint=layoutHint(x)
  if(!hint||pool.some(p=>p.ref===x.ref))continue
  pool.push({ref:x.ref,hint})
 }
 const rate=moves=>{
  checked++
  const screen=placementScreen(d,moves,clearance)
  if(screen.issues.length){screen.issues.forEach(v=>rejected.add(v));return null}
  const changes=placementChanges(items,moves)
  const worse=changes.filter(v=>v.gain< -1e-6)
  if(worse.length){worse.forEach(v=>rejected.add(v.item.ref+' 会增加 #'+v.item.id+' '+v.item.chip+' 的距离'));return null}
  const gain=changes.filter(v=>group.includes(v.item)&&v.item.kind!=='loop').reduce((a,b)=>a+b.gain,0)
  return gain>.0001?{moves,changes,gain,screen}:null
 }
 let plans=[]
 for(const {ref,hint} of pool.slice(0,8)){
  const next=[...plans]
  for(const base of [null,...plans])for(const scale of [1,.5,.25]){
   const m={ref,dx:hint[0]*scale,dy:hint[1]*scale}
   const q=rate([...(base?.moves||[]),m])
   if(q)next.push(q)
  }
  plans=next.sort((a,b)=>b.gain-a.gain).slice(0,16)
 }
 return {best:plans[0],checked,rejected:[...rejected],limited:pool.length>8}
}
if(typeof module!=='undefined'&&module.exports)module.exports={placementScreen,placementChanges,placementPlans}
