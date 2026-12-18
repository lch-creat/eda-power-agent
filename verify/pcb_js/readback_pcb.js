// VoltReach V0.4：读取当前隔离工程 PCB 的真实结构化快照（器件/焊盘/走线/过孔/板框/飞线/DRC）
const A = __ARGS__ || {};
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const norm = x => (x && x.value) || x || [];
const safe = async (fn) => { try { return { ok: true, value: await fn() }; } catch (e) { return { ok: false, err: String((e && e.message) || e), code: e && e.code }; } };

await sleep(300);
let state = null;
for (let i = 0; i < 80; i++) {
  try { state = await eda.dmt_Project.getReadyState(); } catch (e) { state = 'ERR:' + e; }
  if (state === 'ready') break;
  await sleep(250);
}
const out = { ok: true, state, errors: [], capturedAt: Date.now() };
if (state !== 'ready') out.errors.push('工程未就绪: ' + state);
const proj = await safe(() => eda.dmt_Project.getCurrentProjectInfo());
out.project = proj.ok ? proj.value : null;
if (A.projectUuid) {
  const pu = out.project && (out.project.uuid || out.project.projectUuid);
  if (pu !== A.projectUuid) { out.ok = false; out.errors.push('工程 UUID 不符，拒绝回读：' + pu + ' vs ' + A.projectUuid); return out; }
}
const boards = await safe(() => eda.dmt_Board.getAllBoardsInfo());
out.boards = boards.ok ? norm(boards.value) : null;
const pcbs = await safe(() => eda.dmt_Pcb.getAllPcbsInfo());
out.pcbs = pcbs.ok ? norm(pcbs.value) : null;
if (!out.pcbs || !out.pcbs.length) { out.ok = false; out.errors.push('工程内没有 PCB'); return out; }
// V0.4.1：固定目标，不回退首板；未指定 pcbUuid 时必须唯一
let pcb = null;
if (A.pcbUuid) {
  if (out.pcbs.length !== 1) { out.ok = false; out.errors.push('工程内 PCB 不唯一（' + out.pcbs.length + ' 块），拒绝回读'); return out; }
  pcb = out.pcbs.find(p => p.uuid === A.pcbUuid);
  if (!pcb) { out.ok = false; out.errors.push('目标 PCB 不存在（uuid=' + A.pcbUuid + '），拒绝回读（不回退首板）'); return out; }
} else {
  if (out.pcbs.length !== 1) { out.ok = false; out.errors.push('未指定 pcbUuid 且工程内 PCB 不唯一（' + out.pcbs.length + ' 块），拒绝回退首板'); return out; }
  pcb = out.pcbs[0];
}
out.pcb = pcb;
const tabId = await eda.dmt_EditorControl.openDocument(pcb.uuid);
out.docReady = !!(tabId && await eda.dmt_EditorControl.waitForDocumentReady(tabId));
out.tabId = tabId || null;

const stack = await safe(() => eda.pcb_Layer.getStackup());
out.stackup = stack.ok ? stack.value : null;
const layers = await safe(() => eda.pcb_Layer.getAllLayers());
out.layers = layers.ok ? norm(layers.value).map(l => ({ id: l.id, name: l.name, type: l.type, locked: l.locked })) : null;
const rules = await safe(() => eda.pcb_Drc.getCurrentRuleConfiguration());
out.ruleName = rules.ok && rules.value ? rules.value.name : null;
out.ruleConfig = rules.ok && rules.value ? rules.value.config : null;

const netRes = await safe(async () => norm(await eda.pcb_Net.getAllNetsName()).filter(n => n));
out.net_names = netRes.ok ? netRes.value : null;
if (!netRes.ok) out.errors.push('nets: ' + netRes.err);

const compRes = await safe(async () => norm(await eda.pcb_PrimitiveComponent.getAll()).map(c => {
  let fp = null; try { fp = c.getState_Footprint(); } catch (e) {}
  return {
    id: c.getState_PrimitiveId(), designator: c.getState_Designator(), name: c.getState_Name(),
    layer: c.getState_Layer(), x: c.getState_X(), y: c.getState_Y(), rotation: c.getState_Rotation(),
    footprint: fp, addIntoBom: c.getState_AddIntoBom ? c.getState_AddIntoBom() : null,
  };
}));
out.components = compRes.ok ? compRes.value : null;
if (!compRes.ok) out.errors.push('components: ' + compRes.err);

const padRes = await safe(async () => norm(await eda.pcb_PrimitivePad.getAll()).map(p => ({
  id: p.getState_PrimitiveId(), padNumber: p.getState_PadNumber(), net: p.getState_Net(), layer: p.getState_Layer(),
  x: p.getState_X(), y: p.getState_Y(), rotation: p.getState_Rotation(), pad: p.getState_Pad(), hole: p.getState_Hole(),
  padType: p.getState_PadType ? p.getState_PadType() : null, metallization: p.getState_Metallization ? p.getState_Metallization() : null,
})));
out.pads = padRes.ok ? padRes.value : null;
if (!padRes.ok) out.errors.push('pads: ' + padRes.err);

const lineRes = await safe(async () => norm(await eda.pcb_PrimitiveLine.getAll()).map(l => ({
  id: l.getState_PrimitiveId(), net: l.getState_Net(), layer: l.getState_Layer(),
  x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY(),
  width: l.getState_LineWidth(), locked: l.getState_PrimitiveLock ? l.getState_PrimitiveLock() : null,
})));
out.lines = lineRes.ok ? lineRes.value : null;
if (!lineRes.ok) out.errors.push('lines: ' + lineRes.err);

const viaRes = await safe(async () => norm(await eda.pcb_PrimitiveVia.getAll()).map(v => ({
  id: v.getState_PrimitiveId(), net: v.getState_Net(), x: v.getState_X(), y: v.getState_Y(),
  hole: v.getState_HoleDiameter(), diameter: v.getState_Diameter(), viaType: v.getState_ViaType(),
  locked: v.getState_PrimitiveLock ? v.getState_PrimitiveLock() : null,
})));
out.vias = viaRes.ok ? viaRes.value : null;
if (!viaRes.ok) out.errors.push('vias: ' + viaRes.err);

const polyRes = await safe(async () => norm(await eda.pcb_PrimitivePolyline.getAll()).map(p => {
  let src = null; try { const poly = p.getState_Polygon(); src = poly && poly.getSource ? poly.getSource() : (poly && poly.polygon ? poly.polygon : null); } catch (e) { src = null; }
  return { id: p.getState_PrimitiveId(), net: p.getState_Net(), layer: p.getState_Layer(), width: p.getState_LineWidth(), polygon: src };
}));
out.polylines = polyRes.ok ? polyRes.value : null;
if (!polyRes.ok) out.errors.push('polylines: ' + polyRes.err);

// 飞线（分页读全）
const ratRes = await safe(async () => {
  const items = []; let cursor = undefined; let pages = 0;
  while (pages < 30) {
    pages++;
    const opts = { limit: 200 }; if (cursor) opts.cursor = cursor;
    const r = await eda.pcb_Document.getRatlines(opts);
    const val = (r && r.value) ? r.value : r;
    const its = (val && val.items) || [];
    for (const it of its) items.push(it);
    if (!(val && val.hasMore && val.nextCursor)) break;
    cursor = val.nextCursor;
  }
  return items;
});
out.ratlines = ratRes.ok ? ratRes.value : null;
out.ratlinesError = ratRes.ok ? null : ratRes.err;

// DRC：只有明确 state=passed 且 totalCount=0 且 failedItems=0 才可视为零违规
if (A.skipDrc) {
  out.drc = { executed: false, skipped: true, note: '预保存快照未执行 DRC；正式 DRC 以保存-关闭-重开后的回读为准' };
} else {
const drc = await safe(() => eda.pcb_Drc.checkDetailed({ includeGroups: true }));
if (drc.ok) {
  const r = drc.value || {};
  const vs = r.violations || [];
  out.drc = {
    executed: true, state: r.state || null, totalCount: typeof r.totalCount === 'number' ? r.totalCount : null,
    failedItems: typeof r.failedItems === 'number' ? r.failedItems : null,
    groups: r.groups || null, checkedAt: r.checkedAt || null,
    violations: vs.slice(0, 200),
    violations_truncated: vs.length > 200,
  };
} else {
  out.drc = { executed: false, state: drc.value && drc.value.state ? drc.value.state : 'error', error: drc.err, code: drc.code || null,
              result: drc.value || null };
}
}
out.ok = out.errors.length === 0 && !!out.docReady;
return out;
