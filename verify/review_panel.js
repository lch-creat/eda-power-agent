// Embedded inside the workbench. Only catalog links leave the local report.
const audit=D.review, rows=Object.values(audit.components), mismatch=rows.filter(x=>x.state==='mismatch')
const volts=a=>a?a.volts.toFixed(5).replace(/0$/,'')+' V':'待核实'
const stageRefs=s=>[...(s.feedforward||[]),...(s.upper||[]),...(s.lower||[]),...s.boot]
const link=(box,url,label)=>{if(!url||!url.startsWith('https://'))return
 const a=text(box,label,'a');a.href=url;a.target='_blank';a.rel='noopener noreferrer'}
const tabs=$('auditTabs'), body=$('auditBody')
let mode='tree',filter='mismatch',focusPair=null
const counts={mismatch:mismatch.length,unknown:rows.filter(x=>x.state==='unknown').length,all:rows.length}
const changed=audit.stages.filter(s=>s.changed)
function showAudit(k){
 mode=k;$('treeView').hidden=k!=='tree';body.hidden=k==='tree'
 for(const b of tabs.children)b.classList.toggle('on',b.dataset.mode===mode)
 auditBody()
}
for(const [k,l] of [['tree','转换路径'],['actions','修改建议'],['feedback','反馈与布局'],['values','料号核对 · '+counts.mismatch+' 处差异'],['supply','级联总览']]){
 const b=btn(tabs,l,()=>showAudit(k));b.dataset.mode=k
}
const go=(r,n,k)=>{
 choose(r,n);near=true;zoom=true;$('layer').value='0';view(k)
 if(k===1)drawSheet();else drawBoard()
 $('nav').scrollIntoView({block:'start'})
}
function partRow(box,x,role=''){
 const a=text(box,'','div');a.className='checkRow '+x.state
 const head=text(a,'','div')
 text(head,[role,x.ref].filter(Boolean).join(' · '),'strong')
 text(head,(x.label||'未标值')+'　/　'+(x.catalog||'未收录'),'div')
 const m=text(a,'','div')
 text(m,x.model||'料号缺失','div')
 link(m,x.url,'查料号规格 ↗')
 const tools=text(a,'','div');tools.className='mini'
 if(D.page)btn(tools,'原理图',()=>go(x.ref,null,1))
 btn(tools,'PCB',()=>go(x.ref,null,2))
}
function auditBody(){
 body.replaceChildren()
 const x=audit.components[ref],hint=$('checkHint')
 hint.replaceChildren()
 if(x&&D.page){
  text(hint,x.state==='mismatch'?'标注与料号不符':x.state==='match'?'标称值一致':'规格待核实','strong')
  text(hint,'图纸 '+(x.label||'未知')+'　料号 '+(x.catalog||'未知'),'div')
  link(hint,x.url,'查料号规格 ↗')
  hint.className=x.state==='mismatch'?'note':'hint'
 }else hint.className=''
 if(mode==='tree')return
 if(mode==='actions'){drawActions(body);return}
 if(mode==='supply'){drawSupply(body);return}
 if(!D.page){text(body,'需要同版原理图的型号、标注与引脚信息。仅有 PCB 时可查看转换路径，未执行料号和反馈核对。','p').className='note';return}
 if(mode==='values'){
  const actions=text(body,'','div');actions.className='mini'
  for(const [k,l] of [['mismatch','差异'],['unknown','待核实'],['all','全部']]){
   btn(actions,l+' '+counts[k],()=>{filter=k;auditBody()}).classList.toggle('on',filter===k)
  }
  text(body,'仅核对已收录 R、C、L 的标称值。左侧依次为图纸标注 / 料号规格。橙色行请结合 BOM 和实物确认。').className='hint'
  for(const r of rows.filter(r=>filter==='all'||r.state===filter))partRow(body,r)
  if(!counts[filter])text(body,'当前分类无记录。')
  return
 }
 const opts=text(body,'','div');opts.className='mini'
 stages.forEach((t,i)=>btn(opts,t.chip+' · '+t.output,()=>select(i)).classList.toggle('on',i===selected))
 if(D.supply?.nodes.some(n=>n.chip===ref&&n.kind==='LDO')){
  text(body,ref+' 为 LDO。当前仅核对引脚映射与上下游，未按开关电源计算反馈。')
  btn(body,'查看级联总览',()=>showAudit('supply'))
  return
 }
 const s=audit.stages[selected],t=stages[selected]
 if(!s){text(body,'没有可检查的转换级。');return}
 text(body,s.chip+'  '+(s.model||'未识别型号')+'　→　'+t.output,'h3')
 if(!s.source){text(body,s.state).className='note';return}
 const src=text(body,'','div');src.className='hint'
 if(s.source.custom)src.className='note'
 link(src,s.source.url,'芯片手册 ↗');text(src,'　'+s.source.note+' · 参考电压 '+s.source.vref+' V','span')
 if(s.upper){
  if(s.feedforward?.length){
   text(body,'反馈上臂并联电容 '+s.feedforward.join('、')+' · 按理想直流开路计算。漏电、动态响应与稳定性未核实。').className='note'
   for(const r of s.feedforward)partRow(body,audit.components[r],'跨上臂')
  }
  const pair=text(body,'','div');pair.className='resultPair'
  for(const [label,v] of [['按图纸阻值',s.label],['按料号阻值',s.catalog]]){
   const tile=text(pair,'','div');text(tile,label,'div');text(tile,volts(v),'strong')
   if(v)text(tile,'上臂 '+ +(v.upper_ohm/1000).toFixed(6)+' kΩ　下臂 '+ +(v.lower_ohm/1000).toFixed(6)+' kΩ','small')
  }
  const diff=[...s.upper,...s.lower].some(r=>audit.components[r].state==='mismatch')
  const explain=s.changed?'两组阻值推算相差 '+Math.abs(s.label.volts-s.catalog.volts).toFixed(5).replace(/0$/,'')+' V。请先核对反馈电阻和 BOM。':s.changed===null?'缺少可用阻值，保留能核算的一组。':diff?'两组阻值比例相同，输出推算相同。阻值仍有差异，请核对。':'两组分压推算一致。'
  text(body,explain).className=diff||s.changed===null?'note':'hint'
  text(body,'输出 ≈ 参考电压 × (1 + 上臂 / 下臂)。仅作理想稳压推算，未计容差和输入限制，不能代替实测。').className='hint'
  feedbackUI(body,s,t)
  const tools=text(body,'','div');tools.className='mini'
  btn(tools,'看反馈原图',()=>go(s.upper[0],s.fb,1))
  btn(tools,'高亮 FB',()=>go(s.chip,s.fb,2));btn(tools,'高亮 SW',()=>go(s.chip,t.switch,2))
  text(body,'图纸标注 / 料号规格 · 橙色表示差异','small')
  for(const r of [...s.upper].reverse())partRow(body,audit.components[r],'上臂')
  for(const r of s.lower)partRow(body,audit.components[r],'下臂')
 }else text(body,s.state+'，暂停推算。').className='note'
 if(s.source.boot_value){
  text(body,'自举电容 · 手册建议 '+s.source.boot_value,'h3')
  if(s.boot.length){
   const result=k=>{const r=s.boot_check[k];return r.matches===null?'待核实':(r.farads*1e9).toFixed(2)+' nF'+(r.matches?'，符合建议标称值':'，与建议不同')}
   text(body,'并联标称合计 · 图纸 '+result('label_si')+'　料号 '+result('catalog_si')).className='hint'
  }
  if(!s.boot.length)text(body,'未识别到跨 BOOT 和 PH 的电容，请核实。')
  for(const r of s.boot)partRow(body,audit.components[r],'自举')
 }
 text(body,'关键布局 · 点距离查看两端','h3')
 const gap=s.spacing
 if(gap?.reason)text(body,'FB 与 SW · '+gap.reason).className='hint'
 else if(gap){
  btn(body,'查看 FB 与 SW 最近位置 · '+(gap.layer===1?'顶层':'底层')+' · 约 '+gap.mm.toFixed(3)+' mm',()=>{
   go(s.chip,s.fb,2);$('layer').value=String(gap.layer)
   focusPair={gap,sw:t.switch,fb:s.fb};drawBoard()
  }).className='on'
  text(body,'仅比较同层'+(D.regions?'走线和填充轮廓':'走线，未提供填充轮廓')+'。不含焊盘、过孔和轮廓包含关系，不能替代 DRC 或预测噪声。').className='hint'
 }
 if(s.skipped_distances?.length)text(body,'测距端点不唯一，已跳过 '+s.skipped_distances.map(d=>d.ref+' '+d.tag).join('、')+'。请按焊盘 ID 复核。').className='note'
 const inputs=s.distances.filter(d=>d.tag==='VIN 旁路'&&s.distances.some(x=>x.ref===d.ref&&x.tag==='地回路')).map(d=>({r:d.ref,v:d.mm,g:s.distances.find(x=>x.ref===d.ref&&x.tag==='地回路').mm})).sort((a,b)=>Math.max(a.v,a.g)-Math.max(b.v,b.g))
 if(inputs.length){
  const best=inputs[0]
  text(body,'优先复核 '+best.r+' · VIN '+best.v.toFixed(2)+' mm，GND '+best.g.toFixed(2)+' mm。按两端较大距离从小到大选取。').className='note'
 }

 text(body,'PCB 焊盘中心平面直距，未计走线路径、过孔及回流。'+(s.source.bypass_mm?'手册第 3 页建议旁路电容距 VIN、GND 引脚各在 1 mm 内，请对照实物边界复核。':'')+'不能据此判定布局合格。').className='hint'
 const metrics=text(body,'','div');metrics.className='measureList'
 for(const d of s.distances){
  btn(metrics,d.tag+'　'+padName(pins.get(d.a))+' ↔ '+padName(pins.get(d.b))+'　'+d.mm.toFixed(2)+' mm',()=>{
   go(d.ref,d.net,2);focusPair=d;drawBoard()
  })
 }
 if(!s.distances.length)text(body,'暂无可定位的焊盘对。')
}
function measure(svg){
 if(!focusPair)return
 if(focusPair.gap){
  const {gap:d,sw,fb}=focusPair,span=Math.max(180,d.mil*1.6+100)
  const [x,y]=d.p,[u,v]=d.q
  svg.setAttribute('viewBox',[(x+u)/2-span*.65,-(y+v)/2-span*.5,span*1.3,span].join(' '))
  const g=elem(svg,'g',{'pointer-events':'none',id:'tracePair'})
  for(const [net,c] of [[sw,'#ff9741'],[fb,'#41f2de']]){
   for(const r of D.regions||[])if(r.net===net&&r.layer===d.layer){
    elem(g,'path',{d:r.rings.map(z=>'M'+z.map(([a,b])=>a+','+(-b)).join('L')+'Z').join(' '),fill:c,'fill-rule':'evenodd',opacity:.84})
   }
   for(const l of D.lines)if(l.net===net&&l.layer===d.layer)elem(g,'line',{x1:l.x1,y1:-l.y1,x2:l.x2,y2:-l.y2,stroke:c,'stroke-width':l.width,'stroke-linecap':'round'})
  }
  elem(g,'line',{x1:x,y1:-y,x2:u,y2:-v,stroke:'#fff','stroke-width':span*.006})
  for(const [a,b] of [d.p,d.q])elem(g,'circle',{cx:a,cy:-b,r:span*.011,stroke:'#fff','stroke-width':span*.004,fill:'#142636'})
  $('point').textContent='青色 FB（'+d.fb_kind+'） ↔ 橙色 SW（'+d.sw_kind+'） · 同层局部边界约 '+d.mm.toFixed(3)+' mm · 白线标出最近处'
  return
 }
 const d=focusPair,a=pins.get(d.a),b=pins.get(d.b)
 const span=Math.max(300,Math.abs(a.x-b.x)+200,Math.abs(a.y-b.y)+200)
 svg.setAttribute('viewBox',[(a.x+b.x)/2-span*.65,-(a.y+b.y)/2-span*.5,span*1.3,span].join(' '))
 const g=elem(svg,'g',{'pointer-events':'none',id:'measurePair'})
 elem(g,'line',{x1:a.x,y1:-a.y,x2:b.x,y2:-b.y,stroke:'#fff','stroke-width':span*.006,'stroke-dasharray':span*.018})
 for(const p of [a,b]){
  elem(g,'circle',{cx:p.x,cy:-p.y,r:span*.027,fill:'#073d44',stroke:'#fff','stroke-width':span*.005})
  elem(g,'text',{x:p.x,y:-p.y-span*.047,'font-size':span*.038,'text-anchor':'middle',fill:'#fff',stroke:'#0b2633','stroke-width':span*.011,'paint-order':'stroke'},padName(p))
 }
 $('point').textContent=d.tag+' · '+padName(a)+' ↔ '+padName(b)+'　'+d.mm.toFixed(2)+' mm · 虚线为焊盘中心直距'
}
if(D.page){
 const alert=$('auditTop')
 if(changed.length)text(alert,changed.map(s=>s.chip).join('、')+' 的反馈阻值会改变推算输出。选择一路查看依据。','div')
 for(const s of changed)btn(alert,s.chip+(s.source.custom?' · 自填参考值':'')+'　'+volts(s.label)+' → '+volts(s.catalog),()=>{select(audit.stages.indexOf(s));showAudit('feedback')})
 if(!changed.length)text(alert,'料号差异 '+counts.mismatch+' 项，待核实 '+counts.unknown+' 项。可切换到料号核对。')
}else tabs.querySelector('[data-mode=values]').textContent='料号核对 · 缺原图'
if(D.spec?.rails?.length){
 const box=$('trialReview')
 box.hidden=false
 text(box,'试算按设定源电压计算，未用反馈推算替换。实板输出需另行确认。','div')
 for(const r of D.spec.rails){
  const idx=stages.flatMap((s,i)=>s.output===r.net?[i]:[])
  const i=idx.length===1?idx[0]:-1,s=audit.stages[i]
  if(s?.changed)btn(box,s.chip+' · 设定 '+r.source_v+' V　图纸 '+volts(s.label)+'　料号 '+volts(s.catalog),()=>{
   select(i);view(0);showAudit('feedback');$('nav').scrollIntoView({block:'start'})
  })
 }
}
showAudit('tree')
