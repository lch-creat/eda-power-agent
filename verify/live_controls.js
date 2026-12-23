// Included only in an explicitly enabled live desktop report.
const liveTools=text($('side'),'','div')
$('side').insertBefore(liveTools,$('side').querySelector('details'))
liveTools.className='mini'
const liveTitle=text(liveTools,'嘉立创画布定位 · 30 分钟内有效','strong')
liveTitle.style.display='block'
const row=text(liveTools,'','div'),notice=text(liveTools,'','div')
const lugBox=text($('lugButtons').parentNode,'','div')
lugBox.className='mini'
const lugNotice=text(lugBox,'','div')
let requesting=false
async function jump(kind,key,label,status){
 if(requesting)return
 requesting=true
 status.textContent='正在核对 '+label+'…'
 try{
  const response=await fetch(location.pathname,{method:'POST',headers:{'Content-Type':'application/json','X-VoltReach':'locate'},body:JSON.stringify({kind,key})})
  const message=await response.text()
  status.textContent=label+' · '+(message||'连接不可用，请从桌面重新生成。')
 }catch{status.textContent='连接已断开。请保持启动器开启并重新生成报告。'}
 finally{requesting=false}
}
liveRefresh=()=>{
 row.replaceChildren()
 const r=ref,p=activePad
 notice.textContent='请先在嘉立创点对应画布。只调整视图。'
 if(D.page&&(!p||owner(p)))btn(row,'原理图 · '+r,()=>jump('sheet',r,r,notice))
 if(!p||owner(p))btn(row,'PCB · '+r,()=>jump('component',r,r,notice))
 if(p)btn(row,'焊盘 · '+(owner(p)?padName(p):shown(p.id)),()=>jump('pad',p.id,padName(p),notice)).className='on'
}
if(D.spec){
 text(lugBox,'嘉立创 PCB · 定位当前回路','strong')
 for(const [i,[role]] of loopEnds().entries())btn(lugBox,role,()=>{
  const id=loopEnds()[i][1]
  if(pins.has(id))jump('pad',id,D.spec.rails[target].net+' · '+role+' · '+shown(id),lugNotice)
 })
}
