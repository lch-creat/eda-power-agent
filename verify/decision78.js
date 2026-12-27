// Candidate displacements are quantized before any scoring or rejection.
function balancedGain(x,moves){
 // Count each part once. Its least improved endpoint sets the gain.
 const pos=p=>{
  const m=moves.find(v=>p.ref===v.ref)
  return [p.x*.0254+(m?.dx||0),p.y*.0254+(m?.dy||0)]
 }
 return Math.min(...x.pairs.map(pair=>{
  const [a,b]=pos(pair.a),[c,d]=pos(pair.b)
  return pair.mm-Math.hypot(a-c,b-d)
 }))
}
function decisionRisk(items,moves){
 const map=new Map(moves.map(m=>[m.ref,m]))
 const shift=p=>{
  const m=map.get(p.ref)
  return m?[p.x+m.dx/.0254,p.y+m.dy/.0254]:[p.x,p.y]
 }
 for(const x of items){
  if(!x.points.some(p=>map.has(p.ref))||x.kind==='loop')continue
  for(const p of x.pairs){
   const [a,b]=shift(p.a),[c,d]=shift(p.b)
   if(Math.hypot(a-c,b-d)*.0254>p.mm+1e-6)return x.chip+' '+x.ref+' 的'+p.label+'端点变远'
  }
 }
 return ''
}
function decisionSearch(d,items,chip,margin){
 const group=items.filter(x=>x.chip===chip&&(!x.best||x.best.id===x.id))
 const seen=new Set(),reasons=new Map(),pool=[]
 let checked=0
 function reject(s){reasons.set(s,(reasons.get(s)||0)+1)}
 for(const x of group){
  if(!['input','boot','fb'].includes(x.kind)||seen.has(x.ref))continue
  seen.add(x.ref)
  const pads=d.pads.filter(p=>d.owners[p.id]===x.ref)
  if(!/^[RC]\d+$/.test(x.ref)||pads.length!==2||pads.some(p=>p.layer!==1||p.hole)){
   reject(x.ref+' 非顶层双焊盘 R/C');continue
  }
  if(d.bodies78&&d.bodies78[x.ref]?.lock!==false){reject(x.ref+' 已锁定或缺少封装');continue}
  const hint=layoutHint(x)
  if(!hint){reject(x.ref+' 无可同时缩短各端的方向');continue}
  pool.push({ref:x.ref,hint})
 }
 const rank=(a,b)=>b.score-a.score||b.gain-a.gain||a.cost-b.cost||a.key.localeCompare(b.key)
 const rate=moves=>{
  checked++
  const risk=decisionRisk(items,moves)
  if(risk){reject(risk);return}
  const changes=placementChanges(items,moves)
  const worse=changes.find(v=>v.gain< -1e-6)
  if(worse){reject(worse.item.chip+' '+worse.item.ref+' 的'+(worse.item.kind==='loop'?'换流跨度':'关联直距')+'增加');return}
  const gain=changes.filter(v=>group.includes(v.item)&&v.item.kind!=='loop').reduce((a,b)=>a+b.gain,0)
  if(!(gain>=.001)){reject('几何收益不足 0.001 mm');return}
  const screen=placementScreen(d,moves,margin)
  if(screen.issues.length){reject(screen.issues[0]);return}
  const score=changes.filter(v=>group.includes(v.item)&&v.item.kind!=='loop').reduce((s,v)=>s+balancedGain(v.item,moves),0)
  if(score<.001){reject('双端共同改善不足 0.001 mm');return}
  return {moves,screen,gain,score,changes,cost:moves.reduce((s,m)=>s+Math.hypot(m.dx,m.dy),0),key:JSON.stringify(moves)}
 }
 let beam=[],all=[],gentle=[]
 for(const {ref,hint:[x,y]} of pool.slice(0,8)){
  const options=[],unique=new Set()
  for(const scale of [1,.5,.25])for(const angle of [0,-30,30,-60,60]){
   const a=angle*Math.PI/180,c=Math.cos(a),s=Math.sin(a)
   const [dx,dy]=[x*c-y*s,x*s+y*c].map(v=>Math.round(v*scale/.00254)*.00254)
   const k=dx+','+dy
   if(unique.has(k)||!Math.hypot(dx,dy)||Math.hypot(dx,dy)>.508)continue
   unique.add(k)
   const q=rate([{ref,dx,dy}])
   if(q)options.push(q)
  }
  options.sort(rank)
  const next=[...beam,...options]
  all.push(...options)
  const short=[...options].sort((a,b)=>a.cost-b.cost||rank(a,b))[0]
  for(const b of beam)for(const o of new Set([...options.slice(0,4),short].filter(Boolean))){
   const q=rate([...b.moves,...o.moves])
   if(q){next.push(q);all.push(q)}
  }
  // Keep a separate beam whose every displacement is at most 0.26 mm.
  const small=options.filter(o=>o.cost<=.26)
  const alt=[...gentle,...small]
  for(const b of gentle)for(const o of small.slice(0,3)){
   const q=rate([...b.moves,...o.moves])
   if(q){alt.push(q);all.push(q)}
  }
  gentle=alt.sort(rank).slice(0,5)
  beam=next.sort(rank).slice(0,12)
 }
 all=[...new Map(all.map(q=>[q.key,q])).values()].sort(rank)
 const choices=[]
 const take=(name,list)=>{
  const q=list.find(x=>!choices.some(c=>c.key===x.key))
  if(q)choices.push({...q,name})
 }
 take('推荐试排',all)
 if(all.length){
  const best=all[0]
  take('长边优先',all.filter(q=>q.gain>best.gain+.001).sort((a,b)=>b.gain-a.gain||rank(a,b)))
  take('少动器件',all.filter(q=>q.moves.length<best.moves.length).sort((a,b)=>a.moves.length-b.moves.length||rank(a,b)))
  take('小幅移动',all.filter(q=>q.moves.length===best.moves.length&&q.cost<=best.cost*.75&&q.moves.every(m=>Math.hypot(m.dx,m.dy)<=.26)).sort(rank))
  if(choices.length<3)take('其他位置',all)
 }
 const rejected=[...reasons].sort((a,b)=>b[1]-a[1]).map(([s,n])=>s+' ×'+n)
 return {choices,best:choices[0],rejected,checked,limited:pool.length>8,feasible:all.length}
}
const decision78=new Map(),cache78=new Map()
function currentDecision(){
 const key=JSON.stringify([studio.chip,studio.margin])
 if(!cache78.has(key)){
  if(cache78.size>=6)cache78.clear()
  cache78.set(key,decisionSearch(D,geoReview.items,studio.chip,studio.margin))
 }
 const p=cache78.get(key),index=decision78.get(studio.chip)||0
 return {...p,best:p.choices[index]||p.best}
}
function decisionPanel(detail,p){
 const panel=text(detail,'','div')
 panel.id='choices78'
 text(panel,'方案比较 · '+p.feasible+' 组通过初筛 / '+p.checked+' 组尝试','b')
 for(const [i,q] of p.choices.entries()){
  const b=btn(panel,'',()=>{
   decision78.set(studio.chip,i);picked76.delete(studio.chip);studio.show='both';drawBoard()
  })
  b.dataset.option78=i
  b.setAttribute('aria-pressed',String(q.key===p.key78&&!p.custom78))
  text(b,q.name+' · '+q.moves.map(m=>m.ref).join('、'),'b')
  text(b,'逐件保守收益 '+q.score.toFixed(3)+' mm · 直距指标减 '+q.gain.toFixed(3)+' mm · 总位移 '+q.cost.toFixed(3)+' mm','span')
 }
 if(p.best&&!p.issues?.length){
  const changes=p.best.changes
  const card=text(panel,'','div')
  card.className='why78'
  text(card,'当前方案 · 逐端核对','b')
  for(const {item:x,after} of changes){
   if(x.kind==='loop'){
    text(card,x.chip+' / '+x.ref+' 换流最大跨度 '+x.value.toFixed(3)+' → '+after.toFixed(3)+' mm')
    continue
   }
   for(const pair of x.pairs){
    const shifted=t=>{
     const m=p.best.moves.find(m=>m.ref===t.ref)
     return [t.x*.0254+(m?.dx||0),t.y*.0254+(m?.dy||0)]
    }
    const [a,b]=shifted(pair.a),[c,d]=shifted(pair.b)
    text(card,x.ref+' · '+pair.label+' '+pair.mm.toFixed(3)+' → '+Math.hypot(a-c,b-d).toFixed(3)+' mm')
   }
  }
  if(!changes.some(v=>v.item.kind==='loop'))text(card,'未涉及已识别换流端点，不能据此判断换流铜路改善。')
  const gap=geoReview.items.find(x=>x.chip===studio.chip&&x.kind==='gap')
  if(changes.some(v=>v.item.kind==='fb'))text(card,'原板 FB / SW 最近铜边'+(gap?' '+gap.value.toFixed(3)+' mm':'未判定')+'，移动后需重铺铜复算。')
 }
 if(p.custom78)text(panel,'已自选子集，以下按当前勾选重新核算。')
 if(p.rejected.length)text(panel,'排除原因 · '+p.rejected.slice(0,3).join('；'))
 if(!p.choices.length)text(panel,'建议保留原位。当前没有满足条件的移动组合。')
 text(panel,'先排除端点变远、换流最大跨度增加和空间冲突，双端器件按改善较少的一端计，逐件相加排序；同分比较最长直距缩短量，再选位移小的。未预测铜路和 FB / SW 净距。')
}
if(typeof module!=='undefined'&&module.exports)module.exports={decisionSearch,decisionRisk,balancedGain}
