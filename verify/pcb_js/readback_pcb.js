// VoltReach V0.4 / V0.4.2：读取当前隔离工程 PCB 的真实结构化快照（器件/焊盘/走线/过孔/板框/飞线/DRC）
// V0.4.2：只接受真实数组或 {value:数组}；null/缺字段记为采集错误并令 out.ok=false，不得当作空列表。
// 飞线分页必须 items 为数组、hasMore 为布尔；hasMore=true 必须有 nextCursor，超过 30 页仍未结束或任一分页异常即报错。
const A = __ARGS__ || {};
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const safe = async (fn) => { try { return { ok: true, value: await fn() }; } catch (e) { return { ok: false, err: String((e && e.message) || e), code: e && e.code }; } };
const strictList = (r) => Array.isArray(r) ? r : ((r && typeof r === 'object' && Array.isArray(r.value)) ? r.value : null);
const mustList = (r, label) => { const a = strictList(r); if (a === null) throw new Error(label + ' 返回非数组（' + (r === null ? 'null' : typeof r) + '），拒绝按空列表处理'); return a; };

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
const boardsRes = await safe(async () => mustList(await eda.dmt_Board.getAllBoardsInfo(), 'boards'));
out.boards = boardsRes.ok ? boardsRes.value : null;
if (!boardsRes.ok) out.errors.push('boards: ' + boardsRes.err);
const pcbsRes = await safe(async () => mustList(await eda.dmt_Pcb.getAllPcbsInfo(), 'pcbs'));
out.pcbs = pcbsRes.ok ? pcbsRes.value : null;
if (!pcbsRes.ok) out.errors.push('pcbs: ' + pcbsRes.err);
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
const layersRes = await safe(async () => mustList(await eda.pcb_Layer.getAllLayers(), 'layers').map(l => ({ id: l.id, name: l.name, type: l.type, locked: l.locked })));
out.layers = layersRes.ok ? layersRes.value : null;
if (!layersRes.ok) out.errors.push('layers: ' + layersRes.err);
const rules = await safe(() => eda.pcb_Drc.getCurrentRuleConfiguration());
out.ruleName = rules.ok && rules.value ? rules.value.name : null;
out.ruleConfig = rules.ok && rules.value ? rules.value.config : null;

const netRes = await safe(async () => mustList(await eda.pcb_Net.getAllNetsName(), 'net_names').filter(n => n));
out.net_names = netRes.ok ? netRes.value : null;
if (!netRes.ok) out.errors.push('nets: ' + netRes.err);

const compRes = await safe(async () => mustList(await eda.pcb_PrimitiveComponent.getAll(), 'components').map(c => {
  let fp = null; try { fp = c.getState_Footprint(); } catch (e) {}
  return {
    id: c.getState_PrimitiveId(), designator: c.getState_Designator(), name: c.getState_Name(),
    layer: c.getState_Layer(), x: c.getState_X(), y: c.getState_Y(), rotation: c.getState_Rotation(),
    footprint: fp, addIntoBom: c.getState_AddIntoBom ? c.getState_AddIntoBom() : null,
  };
}));
out.components = compRes.ok ? compRes.value : null;
if (!compRes.ok) out.errors.push('components: ' + compRes.err);

const padRes = await safe(async () => mustList(await eda.pcb_PrimitivePad.getAll(), 'pads').map(p => ({
  id: p.getState_PrimitiveId(), padNumber: p.getState_PadNumber(), net: p.getState_Net(), layer: p.getState_Layer(),
  x: p.getState_X(), y: p.getState_Y(), rotation: p.getState_Rotation(), pad: p.getState_Pad(), hole: p.getState_Hole(),
  padType: p.getState_PadType ? p.getState_PadType() : null, metallization: p.getState_Metallization ? p.getState_Metallization() : null,
})));
out.pads = padRes.ok ? padRes.value : null;
if (!padRes.ok) out.errors.push('pads: ' + padRes.err);

const lineRes = await safe(async () => mustList(await eda.pcb_PrimitiveLine.getAll(), 'lines').map(l => ({
  id: l.getState_PrimitiveId(), net: l.getState_Net(), layer: l.getState_Layer(),
  x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY(),
  width: l.getState_LineWidth(), locked: l.getState_PrimitiveLock ? l.getState_PrimitiveLock() : null,
})));
out.lines = lineRes.ok ? lineRes.value : null;
if (!lineRes.ok) out.errors.push('lines: ' + lineRes.err);

const viaRes = await safe(async () => mustList(await eda.pcb_PrimitiveVia.getAll(), 'vias').map(v => ({
  id: v.getState_PrimitiveId(), net: v.getState_Net(), x: v.getState_X(), y: v.getState_Y(),
  hole: v.getState_HoleDiameter(), diameter: v.getState_Diameter(), viaType: v.getState_ViaType(),
  locked: v.getState_PrimitiveLock ? v.getState_PrimitiveLock() : null,
})));
out.vias = viaRes.ok ? viaRes.value : null;
if (!viaRes.ok) out.errors.push('vias: ' + viaRes.err);

const polyRes = await safe(async () => mustList(await eda.pcb_PrimitivePolyline.getAll(), 'polylines').map(p => {
  let src = null; try { const poly = p.getState_Polygon(); src = poly && poly.getSource ? poly.getSource() : (poly && poly.polygon ? poly.polygon : null); } catch (e) { src = null; }
  return { id: p.getState_PrimitiveId(), net: p.getState_Net(), layer: p.getState_Layer(), width: p.getState_LineWidth(), polygon: src };
}));
out.polylines = polyRes.ok ? polyRes.value : null;
if (!polyRes.ok) out.errors.push('polylines: ' + polyRes.err);

// 飞线（分页读全；缺 items/分页字段非法/超过 30 页仍未结束 -> 报错，不得当作 0 条）
const ratRes = await safe(async () => {
  const items = []; let cursor = undefined; let pages = 0; let complete = false;
  while (pages < 30) {
    pages++;
    const opts = { limit: 200 }; if (cursor) opts.cursor = cursor;
    const r = await eda.pcb_Document.getRatlines(opts);
    const val = (r && typeof r === 'object' && r.value !== undefined) ? r.value : r;
    if (!val || typeof val !== 'object') throw new Error('getRatlines 第 ' + pages + ' 页返回无效：' + String(val));
    if (!Array.isArray(val.items)) throw new Error('getRatlines 第 ' + pages + ' 页缺少 items 数组');
    for (const it of val.items) items.push(it);
    if (typeof val.hasMore !== 'boolean') throw new Error('getRatlines 第 ' + pages + ' 页缺少布尔字段 hasMore');
    if (!val.hasMore) { complete = true; break; }
    if (typeof val.nextCursor !== 'string' || !val.nextCursor) throw new Error('getRatlines 第 ' + pages + ' 页 hasMore=true 但缺少 nextCursor（分页不完整）');
    cursor = val.nextCursor;
  }
  if (!complete) throw new Error('getRatlines 超过 30 页仍未结束（分页不完整）');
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
  const vs = Array.isArray(r.violations) ? r.violations : [];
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
out.ok = out.errors.length === 0 && out.docReady === true;
return out;
