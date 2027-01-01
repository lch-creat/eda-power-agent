const A=__ARGS__;try{
function unwrap(r){
 if(r?.ok===false)throw Error(JSON.stringify(r.error).slice(0,180))
 return r?.ok===true&&'value' in r?r.value:r
}
let pages=[];for(let j=0;j<36&&!pages.length;j++){try{pages=await eda.dmt_Schematic.getAllSchematicPagesInfo()||[]}catch{}if(!pages.length)await new Promise(r=>eda.sys_Timer.setTimeoutTimer("vr83"+Math.random(),500,r))}
if(pages.length!==1)throw Error('page count')
const page=pages[0]
const proj=await eda.dmt_Project.getCurrentProjectInfo()
const tab=await eda.dmt_EditorControl.openDocument(page.uuid)
if(!await eda.dmt_EditorControl.waitForDocumentReady(tab,20000)||!await eda.dmt_EditorControl.activateDocument(tab))throw Error('page')
const ctx={projectId:proj.uuid,schematicName:'Schematic1',pageName:page.name}
let boards=[]
for(let tries=0;tries<40&&!boards.length;tries++){
 boards=await eda.dmt_Pcb.getAllPcbsInfo()
 if(!Array.isArray(boards))throw Error('pcb list')
 if(!boards.length)await new Promise(r=>eda.sys_Timer.setTimeoutTimer('vrPC'+Math.random(),400,r))
}
if(!Array.isArray(boards)||boards.length!==1)throw Error('pcb count')
const out={parts:[],projectUuid:proj.uuid,pcbUuid:boards[0].uuid}
if(A.write){
 const found=await eda.lib_Device.search(A.device.name,undefined,undefined,undefined,10,1)
 const matches=found.filter(x=>x.name===A.device.name&&x.libraryUuid===A.library)
 if(matches.length!==1||['uuid','symbolUuid','footprintUuid','supplierId','manufacturerId','footprintName'].some(k=>matches[0][k]!==A.device[k]))throw Error('库标识变化')
 const old=await eda.sch_Netlist.getNetlist('Protel2')
 if(typeof old!=='string'||/[\[(]/.test(old))return {error:'not empty'}
 for(const c of A.parts){
  const v=unwrap(await eda.sch_SourcePrimitiveComponent.add({...ctx,libraryUuid:A.library,name:c.libraryName,
   x:c.x,y:c.y,rotation:0,mirror:false,designator:c.ref,properties:c.properties}))
  if(!v?.primitiveId)throw Error('place '+c.ref)
  const primitiveId=v.primitiveId
  const pins=unwrap(await eda.sch_SourcePin.getGeometry({...ctx,primitiveId}))
  out.parts.push({ref:c.ref,pins,id:primitiveId})
 }
 for(const [i,c] of A.parts.entries()){
  const ps=out.parts[i].pins
  if(!Array.isArray(ps)||ps.length!==Object.keys(c.pins).length)return {...out,error:c.ref+' count'}
  for(const p of ps){
   const num=String(p.pinNumber)
   const pin=c.pins[num]
   if(!pin||['U','D'].includes(c.kind)&&pin.name.toUpperCase()!==String(p.pinName).toUpperCase())return {...out,error:c.ref+' '+p.pinName}
   if(!pin.net){
    unwrap(await eda.sch_SourcePin.setNoConnect({...ctx,primitiveId:out.parts[i].id,pinId:p.pinId,noConnect:true}))
    continue
   }
   const step={left:[-60,0],right:[60,0],top:[0,60],bottom:[0,-60]}[String(p.side).toLowerCase()]
   if(!step)return {...out,error:'direction'}
   const line=[[p.x,p.y],[p.x+step[0],p.y+step[1]]]
   const w=unwrap(await eda.sch_SourcePrimitiveWire.add({...ctx,line,net:pin.net}))
   if(!w?.primitiveId)throw Error('wire')
  }
 }
 if(!await eda.sch_Document.save())throw Error('save')
 const ready=await eda.sch_SourceDocument.waitForPersistReady({projectId:proj.uuid,timeoutMs:30000})
 if(!ready.ok)throw Error('persist')
}
const consistent=await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:30000})
if(!consistent.ok)throw Error('inconsistent')
out.protel=await eda.sch_Netlist.getNetlist('Protel2')
out.erc=await eda.sch_Drc.check(true,false,true)
return out
 }catch(e){return {error:String(e.message).slice(0,220)}}
