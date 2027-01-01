function dualBudget(forward,M,rails,ports,vary){
 let lo=0,hi=Infinity,possible=true,bindings=[]
 const rows=rails.map((r,k)=>{
  const i=ports[k],j=ports[1-k],self=M[i][i]+forward[k][1],cross=M[i][j]
  const own=self*r.a,other=cross*rails[1-k].a,terminal=r.v-(own+other)/1000
  const fixed=k===vary?other:own,slope=k===vary?self:cross
  if(r.low!==null)for(const [sign,v,tag] of [[1,r.low,'电压下限'],[-1,r.high,'电压上限']]){
   const a=sign*slope,b=sign*((r.v*1000-fixed)-1000*v)
   if(Math.abs(a)<1e-12){if(b< -1e-9)possible=false;continue}
   if(a>0){hi=Math.min(hi,b/a);bindings.push([b/a,k,tag])}
   else lo=Math.max(lo,b/a)
  }
  if(r.cap!==null){
   if(k===vary){hi=Math.min(hi,r.cap);bindings.push([r.cap,k,'电流上限'])}
   else if(r.a>r.cap)possible=false
  }
  return {terminal,own,other,change:-other,ground:M[i][i]*r.a+other}
 })
 const feasible=possible&&hi>=lo-1e-10&&hi>=0
 const now=rails[vary].a,inside=feasible&&now>=lo-1e-10&&now<=hi+1e-10
 return {rows,feasible,lo,hi,inside,more:inside?Math.max(0,hi-now):null,
   tags:bindings.filter(([b])=>Math.abs(b-hi)<1e-9)}
}
function screenGround(D,r,pairs){
 const on=r.map((q,i)=>i).filter(i=>r[i].a>0)
 if(!on.length)return {reason:'两路均关断，请先给至少一路设置负载。'}
 if(on.some(i=>r[i].cap!==null&&r[i].a>r[i].cap))
  return {reason:'已超出所填电流上限。换地孔无法降低设定电流，请先调整负载。'}
 if(on.some(i=>r[i].low===null))
  return {reason:'请先填写开启支路的允许电压上下限。下方仍可按压降查看接地组合。'}
 const results=pairs.map((ports,index)=>{
  let margin=Infinity,limiter
  for(const mesh of D.meshes)for(const h of [0,1,2])for(const k of on){
   const i=ports[k],j=ports[1-k],q=r[k],m=mesh.matrix
   const v=q.v*1000-(m[i][i]+D.forward[k][h])*q.a-m[i][j]*r[1-k].a
   const low=v-q.low*1000,high=q.high*1000-v
   if(Math.min(low,high)<margin){
    margin=Math.min(low,high)
    limiter={rail:k,side:low<=high?'下限':'上限'}
   }
  }
  return {index,margin,limiter}
 })
 if(results.some(x=>!Number.isFinite(x.margin)))return {reason:'复算数据不完整，无法排序。'}
 return {results,on,missing:on.some(i=>r[i].cap===null)}
}
function assessIncrement(D,before,after,target,ports,watts,confirmed){
 const names=D.spec.rails.map(r=>r.net),violations=[],missing=[]
 const name=names[target],total=after.reduce((s,r)=>s+r.a*r.v,0)
 const prefix=name+' +'+Number((after[target].a-before[target].a).toPrecision(8))+' A'
 if(!(after[target].a>before[target].a))
  return {valid:false,title:'增量低于当前数值精度。',advice:'',violations,missing:['增量无效']}
 if(watts!==null&&!(Number.isFinite(watts)&&watts>0))
  return {valid:false,title:'请填写正的可用输出功率或留空。',advice:'',violations,missing:['功率输入无效']}
 if(!confirmed)missing.push('核实增载对象和实际地孔')
 if(watts===null)missing.push('填写总输出功率')
 const upper=[],ranges=[]
 if(watts!==null){
  const fixed=after[1-target]
  upper.push([(watts-fixed.v*fixed.a)/after[target].v,'总功率'])
  if(total>watts+1e-10)violations.push('总输出功率超出 '+(total-watts).toFixed(3)+' W')
 }
 // Envelope of the supplied numerical variants, not a bound on physical error.
 let lower=0,possible=true
 const active=after.map(q=>q.a?q:{...q,low:null,high:null})
 for(const mesh of D.meshes)for(const h of [0,1,2]){
  const test=dualBudget(D.forward.map(line=>[0,line[h]]),mesh.matrix,active,ports,target)
  possible=possible&&test.feasible
  lower=Math.max(lower,test.lo)
  for(const [a,k,tag] of test.tags)upper.push([a,names[k]+' '+tag])
  test.rows.forEach((x,k)=>{
   if(!ranges[k])ranges[k]=[x.terminal,x.terminal]
   ranges[k]=[Math.min(ranges[k][0],x.terminal),Math.max(ranges[k][1],x.terminal)]
  })
 }
 after.forEach((q,k)=>{
  if(!q.a){ranges[k]=null;return}
  if(q.cap===null)missing.push(names[k]+' 电流上限')
  else if(q.a>q.cap+1e-10)violations.push(names[k]+' 电流超限')
  if(q.low===null)missing.push(names[k]+' 电压窗')
  else{
   if(ranges[k][0]<q.low-1e-10)violations.push(names[k]+' 存在欠压情形')
   if(ranges[k][1]>q.high+1e-10)violations.push(names[k]+' 存在过压情形')
  }
 })
 const hi=Math.min(...upper.map(v=>v[0]))
 const bindings=[...new Set(upper.filter(v=>Math.abs(hi-v[0])<1e-9).map(v=>v[1]))]
 const feasible=possible&&hi>=lower-1e-10&&hi>=0
 const state=violations.length?'LIMIT_EXCEEDED':missing.length?'UNDETERMINED':'CONDITIONAL'
 const result=violations.length?violations.join('、'):missing.length?'条件不全，暂不能判定':'所填条件内满足'
 let advice='增载后两路源端共需 '+total.toFixed(3)+' W。'
 if(!feasible)advice+='当前接线和已填约束没有共同可用区间，请检查另一支路与供电能力。'
 else if(Number.isFinite(hi)){
  const excess=after[target].a-hi
  advice+='已填约束交集 '+lower.toFixed(4)+'–'+hi.toFixed(4)+' A，上限受 '+bindings.join('、')+' 限制。'
  if(excess>1e-10)advice+='相对计划至少下调约 '+excess.toFixed(4)+' A。'
  if(after[target].a<lower-1e-10)advice+='计划电流低于区间下限，请复核源电压与过压风险。'
 }
 if(missing.length)advice+='待补充：'+missing.join('、')+'。'
 advice+='比较已有网格与正线参数组合，未验证温升、瞬态和上游动态响应。'
 return {valid:true,title:(confirmed?'':'假设接线 · ')+prefix+' · '+result,advice,state,violations,missing,
   total_w:total,range_v:ranges,interval_a:feasible?[lower,Number.isFinite(hi)?hi:null]:null,bindings}
}

function startDual(D){
 const el=id=>document.getElementById('d'+id),rails=D.spec.rails,names=rails.map(r=>r.net)
 const M=D.meshes.at(-1).matrix,paths=D.basis,gs=D.spec.lugs
 const fmt=(x,n=3)=>Math.abs(x)<.5*10**-n?(0).toFixed(n):x.toFixed(n)
 const change=x=>Math.abs(x)<.001?'约 0 mV':(x>0?'升高 ':'降低 ')+fmt(Math.abs(x))+' mV'
 const count=gs.length
 const pairs=gs.flatMap((_,i)=>gs.map((_,j)=>[i,count+j]))
 const label=i=>D.lug_labels?.[i%count]||gs[i%count]
 el('PairTitle').textContent=pairs.length+' 种接地组合'
 let face=0,remembered=[1,1],last=null
 const canvas=el('Heat'),context=canvas.getContext('2d')
 const decoded=paths.map(p=>{
  const raw=atob(p.field.raw),v=new Float32Array(raw.length)
  for(let i=0;i<raw.length;i++){
   const q=raw.charCodeAt(i),s=(q-128)/127
   v[i]=q?s*Math.abs(s)*p.field.peak:NaN
  }
  return v
 })
 function heat(r,ports){
  const field=paths[0].field,w=field.width,h=field.height,n=w*h
  const A=decoded[ports[0]],B=decoded[ports[1]],mag=new Float32Array(2*n),samples=[]
  for(let k=0;k<2*n;k++){
   const x=A[k]*r[0].a+B[k]*r[1].a,y=A[k+2*n]*r[0].a+B[k+2*n]*r[1].a
   const v=mag[k]=Math.sqrt(x*x+y*y)
   if(Number.isFinite(v)&&k%7===0)samples.push(v)
  }
  samples.sort((a,b)=>a-b)
  const max=samples[Math.floor(samples.length*.99)]||0
  el('Max').textContent=(max?'≥ ':'')+fmt(max)+' A/mm'
  const buf=document.createElement('canvas');buf.width=w;buf.height=h
  const g=buf.getContext('2d'),img=g.createImageData(w,h),palette=[[37,72,122],[11,157,150],[255,210,97],[240,92,61]]
  for(let k=0;k<n;k++){
   const v=mag[k+face*n];if(!Number.isFinite(v))continue
   const t=max?Math.min(3,3*Math.sqrt(v/max)):0,j=Math.min(2,Math.floor(t))
   for(let c=0;c<3;c++)img.data[k*4+c]=palette[j][c]*(1+j-t)+palette[j+1][c]*(t-j)
   img.data[k*4+3]=255
  }
  g.putImageData(img,0,0)
  const scale=Math.min(900/w,738/h),x=(940-scale*w)/2,y=(780-scale*h)/2
  context.fillStyle='#112e3b';context.fillRect(0,0,940,780);context.drawImage(buf,x,y,w*scale,h*scale)
  const pitch=D.meshes.at(-1).pitch
  const project=(u,v)=>[x+(u-D.origin[0])*scale/pitch,y+(D.origin[1]-v)*scale/pitch]
  const bVias=new Map(paths[ports[1]].vias.map(v=>[v.id,v.amps]))
  const vias=paths[ports[0]].vias.map(v=>({...v,amps:v.amps*r[0].a+bVias.get(v.id)*r[1].a}))
   .filter(v=>Math.abs(v.amps)>.00005).sort((a,b)=>Math.abs(b.amps)-Math.abs(a.amps)).slice(0,5)
  el('Vias').replaceChildren()
  for(const v of vias){
   context.beginPath();context.arc(...project(v.x,v.y),10,0,2*Math.PI);context.strokeStyle='white';context.lineWidth=2;context.stroke()
   const line=document.createElement('div');line.textContent=v.id+'　'+(v.amps>0?'顶 → 底':'底 → 顶')+'　'+fmt(Math.abs(v.amps)*1000,1)+' mA';el('Vias').append(line)
  }
  if(!vias.length)el('Vias').textContent='无大于 0.05 mA 的模型跨层电流'
  const markers=new Map()
  for(const i of ports){
   const q=paths[i],k=Math.floor(i/count)
   if(!r[k].a)continue
   markers.set(label(i),q.source);markers.set(names[k]+' 地参考',q.sink)
  }
  for(const [name,pt] of markers){
   const [u,v]=project(...pt)
   context.fillStyle='white';context.beginPath();context.arc(u,v,6,0,Math.PI*2);context.fill()
   context.font='bold 23px Microsoft YaHei';context.textAlign=u>700?'right':'left'
   const left=u+(u>700?-10:10)
   context.strokeStyle='#102b38';context.lineWidth=6;context.strokeText(name,left,v-7);context.fillText(name,left,v-7)
  }
  el('Probe').textContent='白圈为跨层电流幅值前五位。移动鼠标查看局部值。'
  canvas.onpointermove=e=>{
   const rect=canvas.getBoundingClientRect()
   const i=Math.floor(((e.clientX-rect.left)*940/rect.width-x)/scale),j=Math.floor(((e.clientY-rect.top)*780/rect.height-y)/scale)
   const v=i>=0&&j>=0&&i<w&&j<h?mag[face*n+j*w+i]:NaN
   el('Probe').textContent=Number.isFinite(v)?'局部约 '+fmt(v,4)+' A/mm　·　X '+fmt(D.origin[0]+(i+.5)*pitch,1)+' / Y '+fmt(D.origin[1]-(j+.5)*pitch,1)+' mil':'此处无回流网格'
  }
 }
 function makeInputs(){
  rails.forEach((r,i)=>{
   const div=document.createElement('div');div.className='tile'
   div.innerHTML='<div class="line between"><h3></h3><select aria-label="接地孔" id="dG'+i+'"></select></div>'+
    '<div class="line between"><strong class="headline" id="dVout'+i+'"></strong><span id="dStatus'+i+'"></span></div>'+
    '<div class="railInfo" id="dEffect'+i+'"></div>'+
    '<div class="line"><label>负载 <input id="dA'+i+'" type="number" min="0" max="10" step="0.01"> A</label><label>源端 <input type="number" id="dS'+i+'" step="0.001"> V</label></div>'+
    '<input type="range" min="0" max="10" step="0.01" aria-label="负载试算" id="dSlider'+i+'">'+
    '<div class="line"><label>允许下限 <input type="number" placeholder="待填" id="dLow'+i+'" step="0.001"></label><label>上限 <input type="number" placeholder="待填" id="dHigh'+i+'" step="0.001"> V</label></div>'+
    '<div class="line top"><label>电流上限 <input type="number" placeholder="未知" id="dLimit'+i+'" step="0.01"> A</label></div>'
   div.querySelector('h3').textContent=r.net
   el('Rails').append(div)
   gs.forEach((g,k)=>el('G'+i).add(new Option(label(k),g)))
   el('Only'+i).textContent='仅 '+r.net
   el('Vary').add(new Option(r.net))
   el('Slider'+i).oninput=()=>{el('A'+i).value=el('Slider'+i).value;update()}
   el('A'+i).oninput=()=>{el('Slider'+i).value=el('A'+i).value;update()}
   for(const f of ['G','S','Low','High','Limit'])el(f+i).oninput=update
   el('Only'+i).onclick=()=>{currents(i===0?[remembered[0],0]:[0,remembered[1]])}
  })
 }
 function currents(a){
  a.forEach((v,i)=>{el('Slider'+i).value=v;el('A'+i).value=v});update()
 }
 function setPorts(pair){
  el('Actual').checked=false
  pair.forEach((n,i)=>el('G'+i).selectedIndex=n%count);update()
 }
 function reset(){
  rails.forEach((r,i)=>{
   el('S'+i).value=r.source_v;el('G'+i).selectedIndex=0
   el('Low'+i).value=r.limits_v?.[0]??'';el('High'+i).value=r.limits_v?.[1]??''
   el('Limit'+i).value=r.max_a??''
  })
  el('Actual').checked=false;el('Watts').value=''
  el('Add').value=D.increment_request?.amps??1;face=0
  el('Vary').selectedIndex=Math.max(0,names.indexOf(D.increment_request?.target));remembered=rails.map(r=>r.amps||1);currents(rails.map(r=>r.amps))
 }
 function read(id){
  const f=el(id)
  return f.validity.badInput?NaN:f.value===''?null:f.valueAsNumber
 }
 let baseline=null,current=null
 function comparePoint(point){
  current=point
  el('Keep').disabled=!point
  el('Restore').disabled=el('Forget').disabled=!baseline
  el('Delta').hidden=!baseline||!point
  const t=el('Diff')
  t.replaceChildren()
  el('What').textContent=''
  if(!baseline||!point)return
  const fields=[['a','电流'],['v','源电压'],['low','下限'],['high','上限'],['cap','限流']]
  const changes=[]
  if(baseline.watts!==point.watts)changes.push('总输出功率')
  if(baseline.add!==point.add)changes.push('增量')
  if(baseline.target!==point.target)changes.push('增载网络')
  const head=t.insertRow()
  for(const name of ['电源','接地点','负载 A','源电压 V','正线 mV','地端 mV','端电压 V','端电压变化','约束状态']){
   const h=document.createElement('th');h.textContent=name;head.append(h)
  }
  const pair=(a,b)=>a===b?a:a+' → '+b
  const brief=(q,x)=>{
   if(!q.a)return '关断'
   const flags=[]
   if(q.low===null)flags.push('电压窗未知')
   else flags.push(x.terminal<q.low-1e-10?'欠压':x.terminal>q.high+1e-10?'过压':'窗内')
   flags.push(q.cap===null?'限流未知':q.a>q.cap?'电流超限':'电流未超限')
   return flags.join(' · ')
  }
  for(const [i,q] of point.r.entries()){
   const a=baseline.r[i],x=baseline.rows[i],y=point.rows[i]
   const g=baseline.ports[i],h=point.ports[i]
   const changed=fields.filter(([key])=>a[key]!==q[key]).map(([key,tag])=>
    tag+' '+(a[key]??'未填')+' → '+(q[key]??'未填')+(['a','cap'].includes(key)?' A':' V'))
   if(g!==h)changed.unshift('接地点')
   if(changed.length)changes.push(names[i]+' 改了'+changed.join('、'))
   const volts=(r,z)=>r.a?fmt(z.terminal,6):'关断'
   const drop=(r,z)=>r.a?fmt(z):'—'
   const tr=t.insertRow()
   for(const col of [names[i],pair(label(g),label(h)),pair(String(a.a),String(q.a)),pair(String(a.v),String(q.v)),
     pair(drop(a,a.a*D.forward[i][1]),drop(q,q.a*D.forward[i][1])),
     pair(drop(a,x.ground),drop(q,y.ground)),pair(volts(a,x),volts(q,y)),
     a.a&&q.a?change((y.terminal-x.terminal)*1000):'—',pair(brief(a,x),brief(q,y))]){
    tr.insertCell().textContent=col
   }
  }
  el('What').textContent=changes.length?changes.join('。')+'。两路一起复算，数值变化包含所有改动。':'已记住这组条件。试试改接地点或拖动负载。'
 }
 el('Keep').onclick=()=>{if(current){baseline=current;comparePoint(current)}}
 el('Forget').onclick=()=>{baseline=null;comparePoint(current)}
 el('Restore').onclick=()=>{
  if(!baseline)return
  baseline.r.forEach((q,i)=>{
   for(const [k,v] of Object.entries({A:q.a,Slider:q.a,S:q.v,Low:q.low,High:q.high,Limit:q.cap}))el(k+i).value=v??''
   el('G'+i).selectedIndex=baseline.ports[i]%count
  })
  el('Add').value=baseline.add
  el('Watts').value=baseline.watts
  el('Vary').selectedIndex=baseline.target
  el('Actual').checked=false
  remembered=baseline.memory.slice()
  update()
  el('G0').dispatchEvent(new Event('input',{bubbles:true}))
 }
 function update(){
  const r=rails.map((_,i)=>({a:read('A'+i),v:read('S'+i),low:read('Low'+i),high:read('High'+i),cap:read('Limit'+i)}))
  const valid=r.every(q=>q.a!==null&&q.a>=0&&q.a<=10&&q.v>0&&q.v<=100&&(q.low===null&&q.high===null||q.low>0&&q.high>=q.low&&q.high<=100)&&(q.cap===null||q.cap>0&&q.cap<=100))
  el('Error').textContent=valid?'':'请检查电流（0–10 A）、源端电压与成对输入的电压上下限。电压和可选电流上限须大于 0 且不超过 100。'
  el('Report').hidden=!valid
  el('Download').disabled=true;el('Download').onclick=null
  el('Decision').textContent='';el('Advice').textContent=''
  el('Rails').stageBudget=null
  el('Rails').groundAdvice=null
  el('Rails').groundNames=null
  if(!valid){el('Rails').dispatchEvent(new Event('trial-ready'));el('Options').replaceChildren();el('Screen').textContent='';comparePoint(null);for(let i=0;i<2;i++)for(const k of ['Vout','Effect','Status'])el(k+i).textContent='—';return}
  r.forEach((q,i)=>{if(q.a>0)remembered[i]=q.a})
  const portKey=[el('G0').value,el('G1').value,el('Vary').selectedIndex].join('|')
  if(el('Actual').dataset.pair!==portKey)el('Actual').checked=false
  el('Actual').dataset.pair=portKey
  const target=el('Vary').selectedIndex,idx=count*el('G0').selectedIndex+el('G1').selectedIndex
  const data=pairs.map(p=>dualBudget(D.forward,M,r,p,target)),sel=data[idx],ports=pairs[idx]
  el('Rails').groundNames=ports.map(label)
  comparePoint({r,ports,rows:sel.rows,memory:remembered.slice(),target,add:el('Add').value,watts:el('Watts').value})
  el('Rails').stageBudget=r.map((q,i)=>{
   const band=dualBudget(D.forward,M,r,ports,i)
   return {...q,terminal:sel.rows[i].terminal,forward:D.forward[i][1]*q.a,band}
  })
  sel.rows.forEach((row,k)=>{
   const q=r[k],v=row.terminal
   el('Vout'+k).textContent=q.a?fmt(v,6)+' V':'关断'
   const warn=[]
   if(q.a&&q.low!==null){if(v<q.low-1e-10)warn.push('欠压');if(v>q.high+1e-10)warn.push('过压')}
   if(q.cap!==null&&q.a>q.cap)warn.push('电流超限')
   el('Status'+k).textContent=!q.a?'不判定':warn.length?warn.join(' · '):q.low===null?'未填电压窗':'电压在窗内'
   el('Effect'+k).textContent=q.a?'单开压降 '+fmt(row.own)+' mV · 另一支路使端电压'+change(row.change)+'。当前地端相对源地 '+fmt(row.ground)+' mV。':'该负载不取流，未判断空载电压。'
  })
  el('Rails').dispatchEvent(new Event('trial-ready'))
  const screen=screenGround(D,r,pairs),options=el('Options')
  options.replaceChildren()
  if(screen.reason)el('Screen').textContent=screen.reason
  else{
   const {results,on,missing}=screen,now=results[idx]
   // Keep the inactive port fixed so it cannot inflate the number of choices.
   const pool=results.filter(x=>ports.every((v,i)=>on.includes(i)||pairs[x.index][i]===v))
   const ranked=pool.filter(x=>x.margin>=-1e-7).sort((a,b)=>b.margin-a.margin||a.index-b.index)
   const best=ranked[0]
   if(best&&best.margin>=0&&best.margin>now.margin+1e-6){
    const dest=pairs[best.index]
    el('Rails').groundAdvice={before:now.margin,after:best.margin,missing,
     from:ports.map(label).join(' / '),to:dest.map(label).join(' / '),
     volts:data[best.index].rows.map(x=>x.terminal),tryPorts:()=>setPorts(dest)}
   }
   const limit=x=>names[x.limiter.rail]+' '+x.limiter.side
   el('Screen').textContent='当前最小余量 '+fmt(now.margin)+' mV，受 '+limit(now)+' 限制。'+
    (on.length===1?'关断路接点固定。':'')+ranked.length+' / '+pool.length+' 组在九次复算中均未越过电压窗。'+
    (missing?'未填的电流上限未计入。':'')+(ranked.length?'点击候选只切换试算接地点。':'请复核负载和源电压。')
   for(const x of ranked.slice(0,3)){
    const b=document.createElement('button'),p=pairs[x.index]
    b.textContent=p.map(label).join(' / ')+' · '+fmt(x.margin)+' mV · '+limit(x)
    b.setAttribute('aria-pressed',String(x.index===idx))
    b.onclick=()=>setPorts(p)
    options.append(b)
   }
  }
  const coupling=M[ports[0]][ports[1]]
  el('Summary').textContent='另一支路每增加 1 A，本路端电压变化约 '+(Math.abs(coupling)<.001?'0':fmt(-coupling))+' mV。'+(Math.abs(coupling)<.001?'小于本页显示精度，不能认定没有耦合。':coupling<0?'参考地电位差使影响方向反转，不能当成稳压能力提升。':'两路共用地铜，增流会使另一端电压降低。')
  const values=D.meshes.map(m=>-m.matrix[ports[0]][ports[1]])
  el('Summary').textContent+=' 三档网格复算范围 '+fmt(Math.min(...values),4)+' 至 '+fmt(Math.max(...values),4)+' mV/A。'
  const add=read('Add'),trial=el('Trial')
  trial.replaceChildren()
  if(!(add>0&&add+r[target].a<=10))trial.textContent='请填写正增量，试算后的电流不能超过界面范围 10 A。'
  else{
   const next=r.map((x,i)=>({...x,a:x.a+(i===target?add:0)}))
   const after=dualBudget(D.forward,M,next,ports,target)
   const tbl=document.createElement('table'),head=tbl.insertRow()
   for(const s of ['端子','电流 A','原电压','增载后','变化','增载后约束']){const th=document.createElement('th');th.textContent=s;head.append(th)}
   after.rows.forEach((x,k)=>{
    const tr=tbl.insertRow(),q=next[k],limits=[]
    if(q.a){
     if(q.low===null)limits.push('电压窗未知')
     else if(x.terminal<q.low-1e-10)limits.push('欠压 '+fmt((q.low-x.terminal)*1000,2)+' mV')
     else if(x.terminal>q.high+1e-10)limits.push('过压 '+fmt((x.terminal-q.high)*1000,2)+' mV')
     else limits.push('电压在窗内')
     if(q.cap===null)limits.push('限流未知')
     else if(q.a>q.cap+1e-10)limits.push('电流超限')
     if(q.a>q.cap&&q.cap!==null||q.low!==null&&(x.terminal<q.low-1e-10||x.terminal>q.high+1e-10))tr.className='bad'
    }
    const cols=[names[k],fmt(r[k].a,2)+' → '+fmt(q.a,2),r[k].a?fmt(sel.rows[k].terminal,5)+' V':'关断',q.a?fmt(x.terminal,5)+' V':'关断',r[k].a?change(1000*(x.terminal-sel.rows[k].terminal)):'—',q.a?limits.join(' · '):'关断']
    for(const c of cols)tr.insertCell().textContent=c
   })
   trial.append(tbl)
   const watts=read('Watts'),confirmed=el('Actual').checked
   const out=assessIncrement(D,r,next,target,ports,watts,confirmed)
   el('Decision').textContent=out.title
   el('Decision').style.color=out.violations.length?'#a23020':out.missing.length?'#885300':'#06665d'
   el('Advice').textContent=out.advice
   if(out.valid){
    el('Download').disabled=false
    el('Download').onclick=()=>{
     const record={schema:'voltreach.increment.v1',snapshot:D.snapshot_sha256,trial:true,
       target:names[target],add_a:add,rails:names,ground_ids:ports.map(i=>gs[i%count]),
       ground_labels:ports.map(label),confirmed,available_w:watts,before:r,after:next,
       before_v:sel.rows.map((v,i)=>r[i].a?v.terminal:null),after_v:after.rows.map((v,i)=>next[i].a?v.terminal:null),
       decision:out}
     const a=document.createElement('a')
     a.href=URL.createObjectURL(new Blob([JSON.stringify(record,null,2)],{type:'application/json'}))
     a.download='VoltReach-increment.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
    }
   }
  }
  const cap=el('Cap');cap.className='detail'
  if(r[1-target].a===0)cap.textContent='另一支路已关断，双开增流区间暂停显示。可查看上表单路试算。'
  else if(r.some(q=>q.low===null))cap.textContent='填入两路允许电压范围后，才计算增流余量。可先选择示例窗口试算。'
  else{
   const tag=sel.tags.map(([,i,k])=>names[i]+' '+k).join('、')
   const info=!sel.feasible?'当前约束下无可用区间。':!sel.inside?'当前电流不在可用区间内。': '仅按当前网格的电压与支路限流（不含总功率）还可增加 '+fmt(sel.more)+' A。'
   cap.textContent=info+(sel.feasible?' 条件区间 '+fmt(sel.lo)+'–'+fmt(sel.hi)+' A，继续增流先碰到 '+tag+'。':'')+
    ' 两路均按接通约束计算。'+(r.some(q=>q.cap===null)?'未填的电流上限未计入。':'')+' 不代表安全载流。'
   if(!sel.inside)cap.classList.add('bad')
  }
  const table=el('Table');table.replaceChildren()
  const header=table.insertRow()
  for(const label of ['地孔组合',...names,'最大压降']){let th=document.createElement('th');th.textContent=label;header.append(th)}
  const scores=data.map((q,j)=>{
   const row=table.insertRow();if(idx===j)row.className='marked'
   const b=document.createElement('button');b.textContent=pairs[j].map(x=>label(x)).join(' / ');b.onclick=()=>setPorts(pairs[j]);row.insertCell().append(b)
   q.rows.forEach((a,i)=>row.insertCell().textContent=r[i].a?fmt(a.terminal,5)+' V':'关断')
   const score=Math.max(0,...q.rows.map((x,i)=>r[i].a?x.own+x.other:0));row.insertCell().textContent=fmt(score,2)+' mV'
   return score
  })
  const min=Math.min(...scores)
  const spans=pairs.map(pair=>{
   const values=D.meshes.flatMap(mesh=>[0,1,2].map(h=>Math.max(0,...pair.map((i,j)=>r[j].a?
     (mesh.matrix[i][i]+D.forward[j][h])*r[j].a+mesh.matrix[i][pair[1-j]]*r[1-j].a:0))))
   return [Math.min(...values),Math.max(...values)]
  })
  const smallest=scores.indexOf(min)
  const close=spans.filter(([low,high])=>low<=spans[smallest][1]&&high>=spans[smallest][0]).length
  if(count>2){
   const indices=pairs.map((_,i)=>i).sort((a,b)=>a===b?0:a===idx?-1:b===idx?1:scores[a]-scores[b])
   const rows=Array.from(table.rows).slice(1)
   for(const j of indices)rows[j].parentElement.append(rows[j])
  }
  el('Compare').textContent='地孔顺序与表头一致。'+(r.every(q=>!q.a)?'两路均已关断。':'按最大压降最小比较，'+scores.map((s,i)=>s<min+.005?pairs[i].map(x=>label(x)).join(' / '):'').filter(Boolean).slice(0,3).join('、')+' 的模型值较低。未据此判断电压合格。')
  if(r.every(q=>q.a>0)&&close>1)el('Compare').textContent+=' 有 '+close+' 组的复算范围与最低值方案重叠，不能据此认定唯一最优。'
  for(const [i,k] of ['Top','Bottom'].entries())el(k).setAttribute('aria-pressed',String(face===i))
  const key=JSON.stringify([ports,r[0].a,r[1].a,face])
  if(key!==last){heat(r,ports);last=key}
 }
 makeInputs()
 el('Both').onclick=()=>currents(remembered);el('Reset').onclick=reset
 el('Top').onclick=()=>{face=0;update()};el('Bottom').onclick=()=>{face=1;update()}
 const unconfirm=()=>{el('Actual').checked=false}
 for(const id of ['G0','G1','Vary'])el(id).addEventListener('input',unconfirm,true)
 el('Vary').onchange=()=>{unconfirm();update()};el('Add').oninput=update
 el('Actual').onchange=update;el('Watts').oninput=update
 const d=D.spec
 el('Basis').textContent='各路正端与地参考焊盘 ID 分别为 '+rails.map(r=>r.net+' '+r.positive+' → '+r.out+'，地参考 '+r.reference).join('；')+'。假设双面铜厚 '+d.copper_um+' µm、层间 '+d.length_mm+' mm、孔铜 '+d.plating_um+' µm、电阻率 '+d.rho+' Ω·m。6 / 5 / 4 mil 三档网格检查，显示采用 4 mil。'
 const sample=document.createElement('button');sample.textContent='试用标称 ±1% 窗口'
 sample.onclick=()=>{rails.forEach((r,i)=>{el('Low'+i).value=Number((r.source_v*.99).toPrecision(10));el('High'+i).value=Number((r.source_v*1.01).toPrecision(10))});update()}
 el('Preset').append(sample);reset()
}
if(typeof module!=='undefined'&&module.exports)module.exports={dualBudget,screenGround,assessIncrement}
