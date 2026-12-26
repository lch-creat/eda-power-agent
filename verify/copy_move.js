// Supplied by copy_trial.py only after a fresh isolated copy is opened.
const a=__MOVE__
const assert=(v,t)=>{if(!v)throw Error(t)}
async function identity(){
 const project=await eda.dmt_Project.getCurrentProjectInfo()
 const doc=await eda.dmt_SelectControl.getCurrentDocumentInfo()
 const bs=await eda.dmt_Pcb.getAllPcbsInfo()
 assert(project?.uuid===a.project&&doc?.uuid===a.pcb&&doc?.parentProjectUuid===a.project&&doc.documentType===3&&
  Array.isArray(bs)&&bs.length===1&&bs[0].uuid===a.pcb,'target changed')
 assert(await eda.dmt_EditorControl.getDocumentReadyState(doc.tabId)==='ready','not ready')
}
await identity()
const regions=await eda.pcb_PrimitiveRegion.getAll()
assert(Array.isArray(regions)&&!regions.length,'region not modeled')
const api=eda.pcb_PrimitiveComponent
function verify(c,p,dx=0,dy=0){
 assert(c&&c.getState_PrimitiveId()===p.id&&c.getState_Designator()===p.ref&&c.getState_PrimitiveLock()===false&&
  c.getState_Layer()===1&&c.getState_Rotation()===p.angle&&c.getState_Footprint()?.uuid===p.fp&&
  Math.abs(c.getState_X()-p.x-dx)<.001&&Math.abs(c.getState_Y()-p.y-dy)<.001,'component mismatch '+p.ref)
}
const all=await api.getAll()
assert(Array.isArray(all)&&all.length===a.count,'component count')
for(const p of a.moves)verify(all.find(c=>c.getState_PrimitiveId()===p.id),p)
const changed=[]
for(const p of a.moves){
 await identity()
 const c=await api.get(p.id)
 verify(c,p)
 const after=await api.modify(p.id,{x:p.x+p.dx,y:p.y+p.dy})
 assert(after,'modify failed')
 verify(await api.get(p.id),p,p.dx,p.dy)
 changed.push(p.ref)
}
await identity()
const pours=await eda.pcb_PrimitivePour.rebuildAllCopperRegions()
assert(Array.isArray(pours),'rebuild failed')
await identity()
assert(await eda.pcb_Document.save(),'save failed')
return {changed,rebuilt:pours.length,saved:true}
