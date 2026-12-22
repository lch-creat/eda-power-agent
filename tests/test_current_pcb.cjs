const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor
const read = new AsyncFunction('eda', fs.readFileSync(path.join(__dirname,'../verify/pcb_js/current_pcb.js'),'utf8'))
const doc={uuid:'pcb',tabId:'tab',parentProjectUuid:'project',documentType:3}
function mock(last=doc){
  let n=0
  const eda={
    dmt_SelectControl:{getCurrentDocumentInfo:()=>n++?last:doc},
    dmt_Project:{getReadyState:()=>'ready',getCurrentProjectInfo:()=>({uuid:'project'})},
    dmt_Pcb:{getAllPcbsInfo:()=>[{uuid:'pcb'}]},
    dmt_EditorControl:{getDocumentReadyState:()=> 'ready'},
    pcb_Layer:{getStackup:()=>({layers:[1,2].map(layerId=>({layerId,kind:'copper'}))})}
  }
  for(const t of ['Component','Pad','Line','Via','Polyline','Pour','Poured','Fill','Region','Arc'])
    eda['pcb_Primitive'+t]={getAll:()=>[]}
  return eda
}
;(async()=>{
  assert.equal((await read(mock())).ok,true)
  assert.equal((await read(mock({...doc,tabId:'other'}))).reason,'FOCUS_CHANGED')
  let e=mock()
  e.dmt_SelectControl.getCurrentDocumentInfo=()=>({...doc,documentType:1})
  assert.equal((await read(e)).reason,'NOT_PCB')
  e=mock()
  e.dmt_Pcb.getAllPcbsInfo=()=>[{uuid:'different'}]
  assert.equal((await read(e)).reason,'MISMATCH')
  e=mock()
  e.pcb_PrimitivePoured.getAll=()=>null
  assert.equal((await read(e)).pourData.complete,false)
  e=mock()
  e.pcb_PrimitivePour.getAll=()=>[{}]
  assert.equal((await read(e)).liveCoverage.counts.Pour,1)
  e=mock()
  e.pcb_PrimitiveLine.getAll=()=>null
  await assert.rejects(read(e),/INVALID_COLLECTION/)
  console.log('7 active document checks OK')
})().catch(e=>{console.error(e);process.exitCode=1})
