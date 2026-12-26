const quality=data.quality,rows=quality.rows
let selected=rows[0]||null
const mm=n=>n.toFixed(3)
function trace(s){return s.route?.pts||s.ends}
function detail(row){
 const [a,b]=row.sides
 const pair=(x,y)=>mm(x)+' → '+mm(y)+' mm'
 if(row.gap)return '同层净距 '+pair(a.direct,b.direct)+' · L'+a.layer+' → L'+b.layer+'。复核跨层耦合和参考地连续性。'
 const parts=['焊盘直距 '+pair(a.direct,b.direct)]
 if(a.route&&b.route){
  parts.push('候选铜路 '+pair(a.route.mm,b.route.mm))
  parts.push('5 mil 复算 '+pair(a.route.check_mm,b.route.check_mm)+' · 换层次数 '+a.route.vias.length+' → '+b.route.vias.length)
 }else parts.push('路径证据不足，仅显示端点连线。')
 return parts.join('　')
}
function advice(r){
 if(r.gap)return '核对最近铜边所在的走线或填充轮廓。反馈电阻变近不能证明抗干扰改善。'
 if(r.loop)return '先确认实际高频电容和整流方向，再比较去回路径及包围面积。共享段不重复相加。'
 if(r.status==='估算变长')return '优先复查。对照走线绕行与过孔位置，尝试移出此器件后再验证。'
 if(r.status!=='估算缩短')return '暂不凭此项保留移动。核对端点、走线与更细网格。'
 if(r.tag.includes('反馈'))return '再看 FB / SW 铜边净距、分压下端接地与取样走线。'
 return '同步检查电容另一端的连接、回流和换层位置。'
}
function paintQuality(){
 const info=el('traceInfo')
 info.replaceChildren()
 for(const [i,b] of [...el('metrics').children].entries())b.setAttribute('aria-pressed',String(rows[i]===selected))
 if(!selected)return
 const r=selected
 add(info,'b',r.chip+' · '+r.ref+' '+r.tag+' / '+r.net+' / '+r.status)
 add(info,'div',detail(r))
 add(info,'small',advice(r))
 for(const [i,s] of r.sides.entries()){
  if(mode===0&&i||mode===2&&!i)continue
  const color=i?'#58edd3':'#ffbf66',pts=trace(s),u=svg.viewBox.baseVal.width/450
  draw('polyline',{points:pts.map(([x,y])=>x+','+(-y)).join(' '),stroke:color,fill:'none','stroke-width':u*(i?2:4),'stroke-linejoin':'round','stroke-dasharray':!s.route||(!i&&mode===1)?u*6:'none'})
  for(const [j,[x,y,l]] of pts.entries()){
   if(j&&pts[j-1][2]!==l)draw('circle',{cx:x,cy:-y,r:6*u,stroke:'white',fill:'none','stroke-width':u})
   if(j===0||j===pts.length-1)draw('circle',{cx:x,cy:-y,r:3*u,fill:color})
  }
 }
}
for(const r of rows){
 const b=add(el('metrics'),'button','')
 b.className=r.status==='估算缩短'?'gain':(/减小|变长/.test(r.status)?'warn':'')
 add(b,'b',r.chip+'  '+r.ref+' · '+r.tag)
 const [x,y]=r.sides.map(s=>r.gap?s.direct:s.route?.mm)
 add(b,'span',r.status+(x!=null&&y!=null?'   '+mm(x)+' → '+mm(y)+' mm':''))
 b.onclick=()=>{selected=r;focusRef=r.ref&&refs.includes(r.ref)?r.ref:'';render();if(innerWidth<840)el('plot').scrollIntoView({block:'center'})}
}
for(const n of quality.notes)add(el('notes'),'div',n)
for(const ref of refs){
 const sub=rows.filter(r=>r.ref===ref&&!r.loop)
 const risk=rows.some(r=>r.gap&&r.status==='净距减小'&&sub.some(t=>t.chip===r.chip))
 let msg='证据有限，暂不推荐'
 if(risk||sub.some(r=>r.status==='估算变长'))msg='优先复查，存在退步'
 else if(quality.matched&&sub.length&&sub.every(r=>r.status==='估算缩短')){
  const sum=sub.reduce((s,r)=>s+r.sides[0].route.mm-r.sides[1].route.mm,0)
  msg='候选铜路缩短 '+mm(sum)+' mm（'+sub.length+' 段）'
 }
 add(el('summary77'),'div',ref+' · '+msg)
}
const loops=rows.filter(r=>r.loop)
if(loops.length)add(el('summary77'),'div','换流候选 · '+loops.filter(r=>r.status==='网格等长').length+' / '+loops.length+' 项网格等长（含共享段）')
for(const r of rows.filter(r=>r.gap))add(el('summary77'),'div',r.chip+' · FB / SW '+r.status+' · '+mm(r.sides[1].direct)+' mm')
