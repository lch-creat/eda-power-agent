const assert=require('node:assert/strict')
const AsyncFunction=Object.getPrototypeOf(async function(){}).constructor
const cases=JSON.parse(require('fs').readFileSync(0,'utf8'))
async function run([g,src,dry],mode){
 let calls=0,reads=0
 const page={uuid:g.page,parentSchematicUuid:g.schematic,name:'demo'}
 const obj=fields=>Object.fromEntries(Object.entries(fields).map(([k,v])=>['getState_'+k,()=>v]))
 const x=g.x+Number(mode==='moved')
 const eda={
  dmt_Project:{getReadyState:()=> 'ready',getCurrentProjectInfo:()=>({uuid:g.project})},
  dmt_Pcb:{getAllPcbsInfo:()=>[{uuid:g.pcb,parentProjectUuid:g.project}]},
  dmt_SelectControl:{getCurrentDocumentInfo:()=>({uuid:g.sheet?g.page:g.pcb,documentType:g.sheet?1:3,
   parentProjectUuid:g.project,tabId:++reads===2&&mode==='changed'?'new':g.tab})},
  dmt_EditorControl:{getDocumentReadyState:()=> 'ready',zoomToRegion:(a,b,c,d,t)=>{
   calls++;assert.equal(t,g.tab);assert.equal((a+b)/2,g.x);assert.equal((c+d)/2,g.y);return mode!=='reject'}},
  dmt_Schematic:{getAllSchematicPagesInfo:()=>[page],getCurrentSchematicPageInfo:()=>page,
   getCurrentSchematicInfo:()=>({uuid:g.schematic,parentProjectUuid:g.project,name:'demo'})},
  sch_Document:{waitForAllDocsConsistent:()=>({ok:true,timeout:false})},
  sch_Netlist:{getNetlist:()=>JSON.stringify({components:[{props:{Designator:g.ref,Value:g.value,'Manufacturer Part':g.model},
   pinInfoMap:Object.fromEntries(Object.entries(g.nets).map(([k,net])=>[k,{net:mode==='net'?'X':net}]))}]})},
  sch_SourcePrimitiveComponent:{get:()=>({ok:true,value:{x,y:g.y,designator:g.ref}})},
  pcb_PrimitiveComponent:{getAll:()=>[obj({Designator:g.ref,PrimitiveId:g.component,X:x,Y:g.y,Layer:g.layer,Rotation:g.rotation})],
   getAllPinsByPrimitiveId:()=>mode==='owner'?[]:[obj({PrimitiveId:g.pad})]},
  pcb_PrimitivePad:{getAll:()=>[obj({PrimitiveId:g.pad,X:x,Y:g.y,Layer:g.layer,PadNumber:g.number,
   Pad:g.shape,Hole:g.hole,Net:mode==='net'?'X':g.net})]}
 }
 const r=await new AsyncFunction('eda',mode==='dry'?dry:src)(eda)
 assert.equal(calls,Number(['zoom','reject'].includes(mode)))
 assert.equal(r.state||r.reason,({zoom:'ZOOM_ACCEPTED',dry:'CHECKED',reject:'ZOOM_FAILED',changed:'FOCUS_CHANGED'})[mode]||'STALE')
}
;(async()=>{for(const test of cases){
 for(const mode of ['zoom','reject','dry','changed','moved'])await run(test,mode)
 if(test[0].sheet||test[0].pad)await run(test,'net')
 if(test[0].pad)await run(test,'owner')
}})().catch(e=>{console.error(e);process.exitCode=1})
