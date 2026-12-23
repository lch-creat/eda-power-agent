// LDO arithmetic uses a single declared operating point, not a device guarantee.
function ldoPoint({vin,out,amps,drop,ig,theta,ambient,tmax,limit}){
 const fields=[vin,out,amps,drop,ig,theta,ambient,tmax,limit]
 if(fields.some(x=>x!=null&&!Number.isFinite(x))||
    [vin,out,theta,limit].some(x=>x!=null&&x<=0)||
    [amps,drop,ig].some(x=>x!=null&&x<0)||
    [ambient,tmax].some(x=>x!=null&&x< -273.15))return {error:'请检查数值、正负号和单位。'}
 if([vin,out,amps].some(x=>x==null))return {error:'请填写输入、目标输出和负载电流。'}
 const head=vin-out,margin=drop==null?null:head-drop/1000
 const spare=limit==null?null:limit-amps
 const warnings=[]
 if(head<0||(margin!=null&&margin< -1e-10))warnings.push('压差不足')
 if(spare!=null&&spare< -1e-10)warnings.push('电流超限')
 if(warnings.length)return {head,margin,spare,warnings}
 const load=out*amps,pass=head*amps
 const loss=ig==null?null:pass+vin*ig/1000
 const rise=theta==null||loss==null?null:loss*theta
 const junction=rise==null||ambient==null?null:ambient+rise
 const thermal=tmax==null||junction==null?null:tmax-junction
 if(thermal!=null&&thermal<0)warnings.push('预计结温超限')
 if([load,pass,loss,rise,junction,thermal].some(x=>x!=null&&!Number.isFinite(x)))return {error:'计算超出数值范围。'}
 return {head,margin,spare,load,pass,loss,rise,junction,thermal,warnings}
}
if(typeof module!=='undefined'&&module.exports)module.exports={ldoPoint}
let loopView=null
const manualLdo=new Map()
function ldoCard(card,n){
 const section=text(card,'','details')
 section.className='stageCalc'
 const point=manualLdo.get(n.chip)||{out:n.nominal==null?'':String(n.nominal)}
 manualLdo.set(n.chip,point)
 section.open=!!point.open
 section.ontoggle=()=>{if(section.isConnected)point.open=section.open}
 text(section,'LDO 压差与温升试算','summary')
 text(section,'按目标稳压工况估算。请填写同一工况的手册参数。压差填所需最大压差，地脚电流填带载值。热阻须与板级条件相符。','p').className='hint'
 const grid=text(section,'','div');grid.className='calcGrid'
 const fields={}
 for(const [key,label] of Object.entries({vin:'输入 V',out:'目标输出 V',amps:'负载 A',drop:'所需压差 mV',limit:'电流上限 A',ig:'地脚电流 mA',theta:'结到环境热阻 °C/W',ambient:'环境温度 °C',tmax:'结温上限 °C'})){
  const a=document.createElement('input')
  a.type='number';a.step='any';a.dataset.ldo=key;a.value=point[key]??''
  a.placeholder=['vin','out','amps'].includes(key)?'必填':'未填不核算'
  if(key==='out'&&n.nominal!=null)a.readOnly=true
  text(grid,label,'label').append(a)
  fields[key]=a
 }
 const tools=text(section,'','div');tools.className='mini'
 if(n.chip===null)btn(tools,'填入演示条件（假设）',()=>{
  for(const [k,v] of Object.entries({vin:5,out:3.3,amps:.2,drop:300,ig:.1,theta:80,ambient:25,tmax:125,limit:.5}))fields[k].value=v
  point.sample=true
  update()
 })
 btn(tools,'清空试算',()=>{
  for(const a of Object.values(fields))if(!a.readOnly)a.value=''
  point.sample=false;update()
 })
 const output=text(section,'','div');output.className='stageResult'
 output.setAttribute('aria-live','polite')
 function update(){
  const values={}
  for(const [k,a] of Object.entries(fields)){
   point[k]=a.value
   values[k]=a.validity.badInput?NaN:a.value===''?null:a.valueAsNumber
  }
  const x=ldoPoint(values)
  output.replaceChildren()
  if(point.sample)text(output,'基于演示假设，可修改。参数与实际芯片无关。','small')
  if(x.error){text(output,x.error,'div');return}
  const show=(k,v,u,m=1)=>k+' '+(v==null?'未核算':(v*m).toFixed(3)+' '+u)
  text(output,[show('可用压差',x.head,'mV',1000),show('压差余量',x.margin,'mV',1000),show('电流上限余量',x.spare,'A')].join(' · '),'div')
  if(x.warnings.length)text(output,x.warnings.join('、'),'strong').className='note'
  if(x.pass==null){text(output,'目标工况未满足，暂停功耗和热估算。');return}
  text(output,[show('输出功率',x.load,'W'),show('压差损耗',x.pass,'W'),show('总损耗',x.loss,'mW',1000)].join(' · '),'div')
  text(output,[show('温升',x.rise,'°C'),show('结温',x.junction,'°C'),show('结温余量',x.thermal,'°C')].join(' · '),'div')
  if(x.margin==null)text(output,'压差要求未填，结果以能够稳压为假设。','small')
 }
 grid.oninput=update
 update()
 text(section,'总损耗 = (输入 − 输出) × 负载电流 + 输入 × 地脚电流。仅估稳态，未核实使能、动态或实板散热。输入仅保留在当前页。','small')
}
function stageTools(card,n){
 if(n.kind==='LDO'){ldoCard(card,n);return}
 const path=D.loops?.find(q=>q.chip===n.chip)
 if(path){
  const group=text(card,'','div');group.className='mini'
  text(group,n.kind==='Buck'?'换流端点 · 输入电容侧':'换流端点 · 整流管与输出电容侧','strong')
  for(const item of path.choices)btn(group,'查 '+item.cap,()=>{
   choose(n.chip,n.switch);view(2);near=false;$('layer').value='0'
   loopView={item,path};drawBoard()
   $('nav').scrollIntoView({block:'start'})
  }).dataset.commutation=item.cap
  text(card,path.reason,'small')
 }
 const spec=D.spec
 if(!spec)return
 const i=spec.rails.findIndex(r=>r.net===n.output)
 if(i<0)return
 const stage=stages.find(t=>t.chip===n.chip)
 const q=spec.rails[i]
 if(n.depth==null||!stage?.positive.includes(q.positive)||!stage.references.includes(q.reference)){
  text(card,'同名输出的参考端点或级次未核实，未绑定试算。','p');return
 }
 const block=text(card,'','div');block.className='stageResult';block.dataset.budget=n.chip
 const row=$('dRails')?.stageBudget?.[i]
 if(!row){block.textContent='试算输入无效，未显示旧结果。';return}
 if(!row.a){block.textContent='此负载关断，未判断空载电压。';btn(card,'调整双路工况',()=>view(3));return}
 const v=row.terminal
 if(v<=0){block.textContent='预测端电压非正，恒流试算超出可解释范围。';return}
 text(block,'试算源端 '+row.v+' V　·　负载 '+row.a+' A　·　端电压 '+v.toFixed(5)+' V','div')
 text(block,'负载功率 '+(v*row.a).toFixed(4)+' W　·　'+(row.low==null?'电压窗未填':'电压余量 '+(1000*Math.min(v-row.low,row.high-v)).toFixed(3)+' mV'),'div')
 const band=row.band,all=$('dRails').stageBudget
 const msg=all.some(x=>x.cap!=null&&x.a>x.cap)?'双路中存在电流超限':all.some(x=>!x.a||x.low==null)?'双开且两路电压窗齐全后可查增流余量':
  !band.inside?'当前工况不在允许区间':Number.isFinite(band.more)?'按已填约束还可增加 '+band.more.toFixed(4)+' A':'无有限增流上界'
 text(block,msg+'。仅计当前模型负载，不代表整级额定值。','small')
 btn(card,'调整双路工况',()=>view(3))
}
function paintLoop(svg,allow){
 const {path,item}=loopView
 const list=$('loopLegend');list.replaceChildren()
 const pts=[]
 for(const t of item.terms){
  for(const id of t.ids){
   const p=pins.get(id)
   if(!p)continue
   const color=t.net===D.ground?'#5ee2e7':t.role.includes('开关')?'#ff909f':'#ffdf74'
   const b=btn(list,t.role+' · '+padName(p),()=>hit(p))
   b.style.borderBottom='4px solid '+color
   if(!allow(p))continue
   pts.push(p)
   elem(svg,'circle',{cx:p.x,cy:-p.y,r:Math.max(unit*1.4,...(p.pad||[]).slice(1,3).filter(Number.isFinite).map(v=>v*.67)),
    fill:'none',stroke:color,'stroke-width':unit*.33,'pointer-events':'none','data-loop-pad':id})
  }
 }
 btn(list,'返回级联总览',()=>{loopView=null;view(0);showAudit('supply');drawBoard()})
 if(pts.length){
  const x=pts.map(p=>p.x),y=pts.map(p=>-p.y),margin=unit*6
  svg.setAttribute('viewBox',[Math.min(...x)-margin,Math.min(...y)-margin,Math.max(...x)-Math.min(...x)+2*margin,Math.max(...y)-Math.min(...y)+2*margin].join(' '))
 }
 $('point').textContent=path.chip+' · '+item.cap+' · 本层可见 '+pts.length+' 个候选端点。'+path.reason
 $('coverage').textContent='红圈为开关侧，黄圈为电源侧，青圈为地端。仅按功能脚和同网关系标出候选，未还原铜路径、环路面积或 EMI。'
}
