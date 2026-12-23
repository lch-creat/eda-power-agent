// The host supplies a known component or pad and the existing document identity.
// This script has no document activation, mutation or persistence path.
const goal=/*TARGET*/;
const where=goal.sheet?context:focus;
const start=await where();
if(!start.ok)return start;
function matches(doc){
 if(goal.sheet)return doc.projectId===goal.project && doc.pcbId===goal.pcb &&
   doc.pageId===goal.page && doc.schematicId===goal.schematic && doc.tabId===goal.tab;
 return doc.project.uuid===goal.project && doc.pcb.uuid===goal.pcb &&
   doc.pcbs.length===1 && doc.tabId===goal.tab;
}
if(!matches(start))return fail('WRONG_TARGET');
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
const entries=x=>Object.entries(x).sort(([a],[b])=>a.localeCompare(b));
if(goal.sheet){
 const ready=await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:20000});
 if(!ready?.ok||ready.timeout!==false)return fail('NOT_READY');
 const data=JSON.parse(await eda.sch_Netlist.getNetlist('JLCEDA'));
 const hits=Object.values(data.components).filter(x=>x.props.Designator===goal.ref);
 if(hits.length!==1||!hits[0].pinInfoMap)return fail('STALE');
 const {props,pinInfoMap}=hits[0];
 const pairs=Object.entries(pinInfoMap).map(([k,v])=>[String(v.number??k),v.net]);
 if((props.Value??null)!==goal.value||(props['Manufacturer Part']??null)!==goal.model||
    pairs.length!==Object.keys(goal.nets).length||!same(entries(Object.fromEntries(pairs)),entries(goal.nets)))return fail('STALE');
 const component=await eda.sch_SourcePrimitiveComponent.get({projectId:start.projectId,
    schematicName:start.schematicName,pageName:start.pageName,designator:goal.ref});
 if(component?.ok!==true||component.value?.designator!==goal.ref||
    component.value.x!==goal.x||component.value.y!==goal.y)return fail('STALE');
}else{
 const objects=list(await eda.pcb_PrimitiveComponent.getAll());
 if(goal.ref){
  const hit=objects.filter(x=>x.getState_Designator()===goal.ref);
  if(hit.length!==1||hit[0].getState_PrimitiveId()!==goal.component)return fail('STALE');
  const obj=hit[0];
  if(!goal.pad&&(obj.getState_X()!==goal.x||obj.getState_Y()!==goal.y||
    obj.getState_Layer()!==goal.layer||obj.getState_Rotation()!==goal.rotation))return fail('STALE');
 }
 if(goal.pad){
  const pads=list(await eda.pcb_PrimitivePad.getAll()).filter(p=>p.getState_PrimitiveId()===goal.pad);
  if(pads.length!==1)return fail('STALE');
  const p=pads[0];
  if(p.getState_X()!==goal.x||p.getState_Y()!==goal.y||p.getState_Layer()!==goal.layer||
    p.getState_Net()!==goal.net||String(p.getState_PadNumber())!==String(goal.number)||
    !same(p.getState_Pad(),goal.shape)||!same(p.getState_Hole()??null,goal.hole))return fail('STALE');
  const owners=[];
  for(const c of objects){
   const pins=list(await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId()));
   if(pins.some(x=>x.getState_PrimitiveId()===goal.pad))owners.push(c.getState_PrimitiveId());
  }
  if(!same(owners,goal.ref?[goal.component]:[]))return fail('STALE');
 }
}
const end=await where();
if(!end.ok||!matches(end)||!same(start,end))return fail('FOCUS_CHANGED');
if(goal.inspect)return {ok:true,state:'CHECKED'};
const {x,y}=goal;
const span=goal.sheet?150:goal.pad?120:320;
const result=await eda.dmt_EditorControl.zoomToRegion(x-span,x+span,y-span,y+span,goal.tab);
if(result!==true)return fail('ZOOM_FAILED');
const after=await where();
if(!after.ok||!matches(after))return fail('CHECK_AFTER');
return {ok:true,state:'ZOOM_ACCEPTED'};
