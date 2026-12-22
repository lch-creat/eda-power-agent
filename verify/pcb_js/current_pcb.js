// Read the focused PCB only. No document activation, save, DRC or window management.
const fail = reason => ({ok:false, reason});
const list = raw => {
  const items = Array.isArray(raw) ? raw : raw?.value;
  if (!Array.isArray(items)) throw Error('INVALID_COLLECTION');
  return items;
};
async function focus() {
  const doc = await eda.dmt_SelectControl.getCurrentDocumentInfo();
  if (!doc?.uuid) return fail('NO_DOCUMENT');
  if (doc.documentType !== 3) return fail('NOT_PCB');
  if (!doc.tabId || !doc.parentProjectUuid) return fail('NO_IDENTITY');
  if (await eda.dmt_Project.getReadyState() !== 'ready' ||
      await eda.dmt_EditorControl.getDocumentReadyState(doc.tabId) !== 'ready')
    return fail('NOT_READY');
  const project = await eda.dmt_Project.getCurrentProjectInfo();
  const owner = project?.uuid || project?.projectUuid;
  const boards = list(await eda.dmt_Pcb.getAllPcbsInfo());
  if (owner !== doc.parentProjectUuid || !boards.every(b=>b?.uuid &&
      (!b.parentProjectUuid || b.parentProjectUuid === owner)) ||
      boards.filter(b=>b.uuid===doc.uuid).length !== 1) return fail('MISMATCH');
  return {ok:true, project:{uuid:owner}, pcb:{uuid:doc.uuid, parentProjectUuid:owner},
          pcbs:boards.map(b=>({uuid:b.uuid})).sort((a,b)=>a.uuid.localeCompare(b.uuid)),
          tabId:doc.tabId};
}
const start = await focus();
if (!start.ok) return start;
const out = {...start, state:'ready', docReady:true, errors:[], liveRead:true,
             drc:{executed:false, skipped:true}, ratlines:null};
async function collect(type, fields) {
  const objects = list(await eda['pcb_Primitive'+type].getAll());
  return objects.map(o=>{
    const row={};
    for (const [key, getter] of Object.entries(fields))
      row[key] = o['getState_'+getter]();
    if (!row.id) throw Error('MISSING_ID');
    return row;
  }).sort((a,b)=>String(a.id).localeCompare(String(b.id)));
}
const base={id:'PrimitiveId'}, position={...base,x:'X',y:'Y'}, common={...position,layer:'Layer',rotation:'Rotation'};
out.components=await collect('Component',{...common,designator:'Designator'});
out.pads=await collect('Pad',{...common,padNumber:'PadNumber',net:'Net',pad:'Pad',hole:'Hole',metallization:'Metallization'});
out.lines=await collect('Line',{...base,layer:'Layer',net:'Net',x1:'StartX',y1:'StartY',x2:'EndX',y2:'EndY',width:'LineWidth'});
out.vias=await collect('Via',{...position,net:'Net',hole:'HoleDiameter',diameter:'Diameter',viaType:'ViaType'});
out.polylines=list(await eda.pcb_PrimitivePolyline.getAll()).map(p=>{
  const shape=p.getState_Polygon();
  return {id:p.getState_PrimitiveId(),net:p.getState_Net(),layer:p.getState_Layer(),
          width:p.getState_LineWidth(),polygon:shape?.getSource?.() ?? shape?.polygon ?? null};
}).sort((a,b)=>String(a.id).localeCompare(String(b.id)));
out.stackup=await eda.pcb_Layer.getStackup();
const unsupported=[];
const counts={};
for (const kind of ['Pour','Poured','Fill','Region','Arc']) {
  try {
    counts[kind]=list(await eda['pcb_Primitive'+kind].getAll()).length;
    if(counts[kind]) unsupported.push(kind);
  } catch {
    counts[kind]=null;
    unsupported.push(kind+'?');
  }
}
const layers=list(out.stackup?.layers).filter(l=>l.kind==='copper').map(l=>l.layerId);
if(layers.length!==2 || !layers.includes(1) || !layers.includes(2)) unsupported.push('stackup');
if(out.polylines.some(p=>!Number.isInteger(p.layer)||layers.includes(p.layer))) unsupported.push('polyline');
out.liveCoverage={counts,unsupported};
if(unsupported.length) out.pourData={complete:false, reasons:unsupported};
const end=await focus();
if(JSON.stringify(start)!==JSON.stringify(end)) return fail('FOCUS_CHANGED');
return out;
