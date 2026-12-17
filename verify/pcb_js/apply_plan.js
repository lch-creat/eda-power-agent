// VoltReach V0.4：在隔离工程的 PCB 内应用布局、板框、显式铜段与通孔（仅当前会话，不触碰工程外文件）
// 入参由调用方注入 const __ARGS__ = {...}：
//   projectUuid, placements{des:{x,y,rotation}}, outline[[x,y]...], outlineWidth,
//   tracks[{id,net,layer,width,x1,y1,x2,y2}], vias[{id,net,x,y,hole,diameter}], reset(bool), save(bool)
const A = __ARGS__ || {};
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const norm = x => (x && x.value) || x || [];
const safe = async (fn) => { try { return { ok: true, value: await fn() }; } catch (e) { return { ok: false, err: String((e && e.message) || e), code: e && e.code }; } };

let state = null;
for (let i = 0; i < 80; i++) {
  try { state = await eda.dmt_Project.getReadyState(); } catch (e) { state = 'ERR:' + e; }
  if (state === 'ready') break;
  await sleep(250);
}
if (state !== 'ready') throw new Error('工程未就绪: ' + state);
const proj = await eda.dmt_Project.getCurrentProjectInfo();
const projectUuid = proj && (proj.uuid || proj.projectUuid);
if (!projectUuid) throw new Error('无法读取工程 UUID');
if (A.projectUuid && projectUuid !== A.projectUuid) throw new Error('工程 UUID 不符，拒绝写入：' + projectUuid + ' vs ' + A.projectUuid);

const pcbs = norm(await eda.dmt_Pcb.getAllPcbsInfo());
if (!pcbs.length) throw new Error('工程内没有 PCB');
const pcb = pcbs.find(p => p.uuid === A.pcbUuid) || pcbs[0];
const tabId = await eda.dmt_EditorControl.openDocument(pcb.uuid);
if (!tabId || !(await eda.dmt_EditorControl.waitForDocumentReady(tabId))) throw new Error('PCB 文档未就绪');

const out = { ok: true, projectUuid, pcbUuid: pcb.uuid, pcbName: pcb.name, reset: {}, placed: [], tracksCreated: [], viasCreated: [], outlineCreated: [], errors: [] };

// 0) 可选重置：仅清理当前隔离 PCB 的走线、过孔、板框（不删除器件/焊盘）
if (A.reset) {
  for (const [label, getter, deleter] of [
    ['lines', () => eda.pcb_PrimitiveLine.getAll(), (ids) => eda.pcb_PrimitiveLine.delete(ids)],
    ['vias', () => eda.pcb_PrimitiveVia.getAll(), (ids) => eda.pcb_PrimitiveVia.delete(ids)],
  ]) {
    const arr = norm(await getter());
    const ids = arr.map(p => p.getState_PrimitiveId());
    if (ids.length) await deleter(ids);
    out.reset[label] = ids.length;
  }
  const polys = norm(await eda.pcb_PrimitivePolyline.getAll());
  const oids = polys.filter(p => p.getState_Layer() === 11).map(p => p.getState_PrimitiveId());
  if (oids.length) await eda.pcb_PrimitivePolyline.delete(oids);
  out.reset.outlines = oids.length;
}

// 1) 器件布局
const comps = norm(await eda.pcb_PrimitiveComponent.getAll());
const byDes = {};
for (const c of comps) byDes[c.getState_Designator()] = c;
const placements = A.placements || {};
for (const des of Object.keys(placements).sort()) {
  const c = byDes[des];
  if (!c) { out.errors.push('缺少器件 ' + des); continue; }
  const p = placements[des];
  await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), { x: p.x, y: p.y, rotation: p.rotation });
  out.placed.push(des);
}
if (out.errors.length) { out.ok = false; return out; }
await sleep(200);

// 2) 板框（层 11，必须用 Polyline）
if (A.outline && A.outline.length >= 3) {
  const old = norm(await eda.pcb_PrimitivePolyline.getAll()).filter(p => p.getState_Layer() === 11);
  if (old.length) await eda.pcb_PrimitivePolyline.delete(old.map(p => p.getState_PrimitiveId()));
  const polyArr = [];
  for (let i = 0; i < A.outline.length; i++) {
    const pt = A.outline[i];
    if (i > 0) polyArr.push('L');
    polyArr.push(pt[0], pt[1]);
  }
  polyArr.push('L', A.outline[0][0], A.outline[0][1]);
  const poly = eda.pcb_MathPolygon.createPolygon(polyArr);
  const r = await safe(() => eda.pcb_PrimitivePolyline.create('', 11, poly, A.outlineWidth || 10, false));
  if (!r.ok) { out.errors.push('板框创建失败: ' + r.err); out.ok = false; }
  else out.outlineCreated.push(r.value && r.value.primitiveId ? r.value.primitiveId : 'ok');
}

// 3) 显式铜段
for (const t of (A.tracks || [])) {
  const r = await safe(() => eda.pcb_PrimitiveLine.create(t.net, t.layer, t.x1, t.y1, t.x2, t.y2, t.width, false));
  if (!r.ok) { out.errors.push('铜段创建失败 ' + t.id + ': ' + r.err); out.ok = false; break; }
  const v = r.value || {};
  const pid = v.primitiveId || (v.getState_PrimitiveId ? v.getState_PrimitiveId() : null);
  out.tracksCreated.push({ id: t.id, primitiveId: pid, net: t.net, layer: t.layer });
}

// 4) 通孔
for (const v of (A.vias || [])) {
  const r = await safe(() => eda.pcb_PrimitiveVia.create(v.net, v.x, v.y, v.hole, v.diameter));
  if (!r.ok) { out.errors.push('过孔创建失败 ' + v.id + ': ' + r.err); out.ok = false; break; }
  const val = r.value || {};
  const pid = val.primitiveId || (val.getState_PrimitiveId ? val.getState_PrimitiveId() : null);
  out.viasCreated.push({ id: v.id, primitiveId: pid, net: v.net, x: v.x, y: v.y });
}

if (out.ok && A.save !== false) {
  await sleep(800);
  const sr = await safe(() => eda.pcb_Document.save());
  out.saved = sr.ok ? !!sr.value : false;
  out.saveErr = sr.ok ? null : sr.err;
} else {
  out.saved = false;
}
out.state = state;
return out;
