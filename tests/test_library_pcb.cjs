// Exercise the same JS that the client receives. No EDA session.
const assert=require('node:assert/strict')
const source=require('node:fs').readFileSync(require('node:path').join(__dirname,'../verify/library_pcb.js'),'utf8')
const AsyncFunction=(async()=>{}).constructor
const invoke=new AsyncFunction('eda','args',source.replace('__ARGS__','args'))
const state=data=>Object.fromEntries(Object.entries(data).map(([k,v])=>['getState_'+k,()=>v]))
async function run(type) {
 const u=state({PrimitiveId:'abc',Designator:'U1',X:0,Y:0,Rotation:0})
 const raw=[[19.69,19.68],[-19.68,19.68],[-19.68,-19.69],[19.69,-19.69]].map(([X,Y],i)=>({
  X,Y,PrimitiveId:'abce'+(36+i),HoleDiameter:12,Diameter:24,Net:'GND'
 }))
 const options={place:true,slots:{U1:[0,0]},pcb:'test',footprint:'23986f99917247c394a9dc77019b6e40'}
 let changed=0,saved=0
 if(type==='other')options.footprint='other'
 if(type==='missing')raw.pop()
 if(type==='net')raw[0].Net='VIN'
 if(type==='foreign')raw[0].PrimitiveId='xxxe36'
 if(type==='duplicate')raw[0]=raw[1]
 if(type==='position')raw[0].X+=1
 if(type==='hole')raw[1].HoleDiameter=14
 const eda={dmt_Project:{getReadyState:()=> 'ready'},dmt_Pcb:{getAllPcbsInfo:()=>[{uuid:'test'}]},
 dmt_EditorControl:{openDocument:()=>1,waitForDocumentReady:()=>true},
 pcb_PrimitiveComponent:{getAll:()=>[u],modify:()=>{changed++;if(type==='after')raw[0].Y+=2;return true}},
 pcb_PrimitiveLine:{getAll:()=>type==='line'?[{}]:[]},pcb_PrimitiveVia:{getAll:()=>raw.map(state)},
 pcb_PrimitivePad:{getAll:()=>[]},pcb_Document:{save:()=>{saved++;return true}}}
 const result=await invoke(eda,options)
 assert.equal(result.ok,type==='valid',type)
 assert.equal(changed,Number(['valid','after'].includes(type)))
 assert.equal(saved,Number(type==='valid'))
}
;(async()=>{for(const t of ['valid','other','missing','net','foreign','duplicate','position','hole','line','after'])await run(t)
console.log('10 library PCB cases OK')})().catch(e=>{console.error(e);process.exitCode=1})
