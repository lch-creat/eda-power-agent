// Focused page only. Source data drives mapping. The native render is display-only.
const fail=reason=>({ok:false,reason});
async function context(){
  const d=await eda.dmt_SelectControl.getCurrentDocumentInfo();
  if(!d?.uuid)return fail('NO_DOCUMENT');
  if(d.documentType!==1)return fail('NOT_SHEET');
  if(!d.tabId||!d.parentProjectUuid)return fail('NO_IDENTITY');
  if(await eda.dmt_Project.getReadyState()!=='ready'||
     await eda.dmt_EditorControl.getDocumentReadyState(d.tabId)!=='ready')return fail('NOT_READY');
  const project=await eda.dmt_Project.getCurrentProjectInfo();
  const pages=await eda.dmt_Schematic.getAllSchematicPagesInfo();
  const boards=await eda.dmt_Pcb.getAllPcbsInfo();
  if(!Array.isArray(pages)||pages.length!==1||!Array.isArray(boards)||boards.length!==1)
    return fail('MULTIPLE');
  const p=await eda.dmt_Schematic.getCurrentSchematicPageInfo();
  const s=await eda.dmt_Schematic.getCurrentSchematicInfo();
  if(project.uuid!==d.parentProjectUuid||s.parentProjectUuid!==project.uuid||
     p.uuid!==d.uuid||p.uuid!==pages[0].uuid||p.parentSchematicUuid!==s.uuid||
     !boards[0].uuid||boards[0].parentProjectUuid!==project.uuid)return fail('MISMATCH');
  return {ok:true,projectId:project.uuid,pcbId:boards[0].uuid,pageId:p.uuid,tabId:d.tabId,
          schematicId:s.uuid,schematicName:s.name,pageName:p.name};
}
const start=await context();
if(!start.ok)return start;
const {projectId,pcbId,pageId,tabId,schematicId,schematicName,pageName}=start;
const ctx={projectId,schematicName,pageName};
const ready=await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:20000});
if(ready?.ok!==true||ready.timeout!==false)return fail('NOT_READY');
const net=JSON.parse(await eda.sch_Netlist.getNetlist('JLCEDA'));
const parts=[],xs=[],ys=[];
for(const entry of Object.values(net.components)){
  const ref=entry.props.Designator;
  if(!ref||!entry.pinInfoMap)return fail('INVALID_PART');
  const item=await eda.sch_SourcePrimitiveComponent.get({...ctx,designator:ref});
  if(!item.ok||item.value?.designator!==ref)return fail('INVALID_PART');
  const {primitiveId,x,y,pins}=item.value;
  const nets=new Map();
  for(const [key,info] of Object.entries(entry.pinInfoMap)){
    const number=String(info.number??key);
    if(nets.has(number)||typeof info.net!=='string')return fail('INVALID_PIN');
    nets.set(number,info.net);
  }
  const rows=[];
  for(const pin of pins){
    const num=String(pin.pinNumber);
    if(!nets.has(num))return fail('INVALID_PIN');
    rows.push({num,net:nets.get(num),x:pin.x,y:pin.y});
    xs.push(pin.x);ys.push(pin.y);nets.delete(num);
  }
  if(nets.size||!rows.length)return fail('INVALID_PIN');
  xs.push(x);ys.push(y);
  parts.push({ref,primitiveId,x,y,pins:rows.sort((a,b)=>a.num.localeCompare(b.num))});
}
if(!parts.length||!xs.every(Number.isFinite)||!ys.every(Number.isFinite))return fail('INVALID_PART');
parts.sort((a,b)=>a.ref.localeCompare(b.ref));
const region={minX:Math.floor(Math.min(...xs))-100,maxX:Math.ceil(Math.max(...xs))+100,
              minY:Math.floor(Math.min(...ys))-100,maxY:Math.ceil(Math.max(...ys))+100};
const ratio=(region.maxY-region.minY)/(region.maxX-region.minX);
const width=Math.floor(Math.min(2200,2400/ratio));
if(width<250||width*ratio<180)return fail('RENDER');
const rr=await eda.sch_Document.renderRegion({...ctx,region,width,format:'png'});
if(!rr.ok||rr.value?.type!=='image/png'||rr.value.size>6000000)return fail('RENDER');
const bytes=new Uint8Array(await rr.value.arrayBuffer());
let data='';
for(let i=0;i<bytes.length;i+=8192)data+=String.fromCharCode(...bytes.subarray(i,i+8192));
const end=await context();
if(JSON.stringify(start)!==JSON.stringify(end))return fail('FOCUS_CHANGED');
return {ok:true,schema:'voltreach.sheet.1',projectId,pcbId,schematicId,pageId,tabId,region,parts,png:btoa(data)};
