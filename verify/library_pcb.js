const A=__ARGS__
try {
const sleep=()=>new Promise(r=>setTimeout(r,350))
let list
for(let j=0;j<65;j++){
 if(await eda.dmt_Project.getReadyState()==='ready'){
  list=await eda.dmt_Pcb.getAllPcbsInfo()
  if(!Array.isArray(list))throw Error('pcb list unreadable')
  if(list.length)break
 }
 await sleep()
}
if(!list?.length)throw Error('pcb not ready')
if(list.length!==1||list[0].uuid!==A.pcb)throw Error('pcb target mismatch')
const tab=await eda.dmt_EditorControl.openDocument(A.pcb)
if(!await eda.dmt_EditorControl.waitForDocumentReady(tab,20000))throw Error('pcb open')
const components=()=>eda.pcb_PrimitiveComponent.getAll()
const cs=await components()
if(!Array.isArray(cs)||cs.length!==Object.keys(A.slots).length||
 new Set(cs.map(c=>c.getState_Designator())).size!==cs.length||
 cs.some(c=>!Object.prototype.hasOwnProperty.call(A.slots,c.getState_Designator())))throw Error('component mismatch')
async function copper(parts){
 const lines=await eda.pcb_PrimitiveLine.getAll(), vias=await eda.pcb_PrimitiveVia.getAll()
 if(!Array.isArray(lines)||lines.length||!Array.isArray(vias))throw Error('existing copper')
 // Verified SOIC-8-EP library revision. Local coordinates in mil.
 const expected=A.footprint==='23986f99917247c394a9dc77019b6e40'
   ? new Map([['e36',[19.69,19.68]],['e37',[-19.68,19.68]],['e38',[-19.68,-19.69]],['e39',[19.69,-19.69]]]):new Map()
 if(vias.length!==expected.size)throw Error('unexpected via count')
 const u=parts.find(c=>c.getState_Designator()==='U1')
 for(const v of vias){
  const uid=u.getState_PrimitiveId(), id=v.getState_PrimitiveId(), key=id.slice(uid.length)
  const xy=expected.get(key)
  if(!uid||!id.startsWith(uid)||!xy||u.getState_Rotation()!==0||v.getState_Net()!=='GND'||
     v.getState_HoleDiameter()!==12||v.getState_Diameter()!==24||
     !(Math.abs(v.getState_X()-u.getState_X()-xy[0])<0.01&&Math.abs(v.getState_Y()-u.getState_Y()-xy[1])<0.01))
    throw Error('unexpected via')
  expected.delete(key)
 }
 return vias.length
}
await copper(cs)
if(A.place){
 for(const c of cs){
  const [x,y]=A.slots[c.getState_Designator()]
  const result=await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(),{x,y,rotation:0});if(result===false)throw Error('modify')
 }
 await copper(await components())
 if(await eda.pcb_Document.save()!==true)throw Error('save')
}
return {ok:true,thermal_vias:await copper(await components()),parts:(await components()).map(c=>({ref:c.getState_Designator(),x:c.getState_X(),y:c.getState_Y(),id:c.getState_PrimitiveId()})),
 pads:(await eda.pcb_PrimitivePad.getAll()).map(p=>({number:p.getState_PadNumber(),x:p.getState_X(),y:p.getState_Y(),shape:p.getState_Pad(),angle:p.getState_Rotation(),net:p.getState_Net()||'',id:p.getState_PrimitiveId()}))}

}catch(e){return {ok:false,error:String(e.message||e).slice(0,250)}}
