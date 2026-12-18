// VoltReach V0.4 / V0.4.2：通过官方 PCB_Document.importChanges 从原理图同步到 PCB（隔离工程，仅当前会话）
// 入参：projectUuid(必填), pcbUuid(必填), schUuid(可选)
// V0.4.1 保护：精确目标（不唯一/不匹配直接拒绝，不回退首板）；同步前只读检查目标为空，否则零写入拒绝。
// V0.4.2：同步前列表只接受真实数组（或 {value:数组}）；importChanges 非 true/抛错/等待超时/保存失败均立即返回
//          结构化失败并停止后续保存（不承诺自动回滚），字段标记 import_attempted/write_attempted/save_attempted/saved。
const A = __ARGS__ || {};
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const strictList = (r) => Array.isArray(r) ? r : ((r && typeof r === 'object' && Array.isArray(r.value)) ? r.value : null);
const errText = (e) => String((e && e.message) || e);

function baseResult() {
  return {
    ok: false, stage: 'init', refused: false,
    imported: false, import_attempted: false, write_attempted: false,
    save_attempted: false, saved: false, saveErr: null, err: null,
    rollback_performed: false, partial_write_possible: false,
    projectUuid: A.projectUuid || null, pcbUuid: A.pcbUuid || null, pcbName: null, boardName: null,
    schematicUuid: null, componentCount: null, padCount: null, pre_counts: null, errors: [], state: null,
  };
}
function refuse(why, stage) {
  const r = baseResult();
  r.refused = true; r.stage = stage || 'guard'; r.reason = why; r.errors.push(why);
  return r;
}
if (!A.projectUuid) return refuse('缺少 projectUuid，拒绝同步', 'guard');
if (!A.pcbUuid) return refuse('缺少 pcbUuid，拒绝同步（禁止回退首板）', 'guard');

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
if (projectUuid !== A.projectUuid) { const r = refuse('工程 UUID 不符，拒绝同步：' + projectUuid, 'guard'); r.projectUuid = projectUuid; return r; }

let boards = null, pcbs = null;
try { boards = strictList(await eda.dmt_Board.getAllBoardsInfo()); } catch (e) { boards = null; }
try { pcbs = strictList(await eda.dmt_Pcb.getAllPcbsInfo()); } catch (e) { pcbs = null; }
if (pcbs === null) return refuse('工程 PCB 列表读取失败或返回非数组，拒绝同步', 'precheck_read');
if (!pcbs.length) return refuse('工程内没有 PCB', 'precheck');
if (pcbs.length !== 1) return refuse('工程内 PCB 不唯一（' + pcbs.length + ' 块），拒绝同步', 'precheck');
const pcb = pcbs.find(p => p.uuid === A.pcbUuid);
if (!pcb) return refuse('目标 PCB 不存在（uuid=' + A.pcbUuid + '），拒绝同步', 'precheck');
const board = (boards || []).find(b => b && b.pcb && b.pcb.uuid === pcb.uuid) || null;
const schUuid = A.schUuid || (board && board.schematic && board.schematic.uuid) || undefined;
const tabId = await eda.dmt_EditorControl.openDocument(pcb.uuid);
if (!tabId || !(await eda.dmt_EditorControl.waitForDocumentReady(tabId))) return refuse('PCB 文档未就绪', 'precheck');

// 同步前只读检查：列表必须是真实数组；PCB 必须全空（器件/焊盘/走线/过孔/层11板框）
const pre = {};
const preDefs = [['components', 'pcb_PrimitiveComponent'], ['pads', 'pcb_PrimitivePad'], ['lines', 'pcb_PrimitiveLine'], ['vias', 'pcb_PrimitiveVia']];
for (const [key, cls] of preDefs) {
  let raw;
  try { raw = await eda[cls].getAll(); } catch (e) { const r = refuse('同步前 ' + key + ' 读取异常：' + errText(e), 'precheck_read'); return r; }
  const arr = strictList(raw);
  if (arr === null) { const r = refuse('同步前 ' + key + ' 返回非数组（' + (raw === null ? 'null' : typeof raw) + '），拒绝按空列表处理', 'precheck_read'); return r; }
  pre[key] = arr.length;
}
{
  let rawP;
  try { rawP = await eda.pcb_PrimitivePolyline.getAll(); } catch (e) { return refuse('同步前 polylines 读取异常：' + errText(e), 'precheck_read'); }
  const polys = strictList(rawP);
  if (polys === null) return refuse('同步前 polylines 返回非数组（' + (rawP === null ? 'null' : typeof rawP) + '），拒绝按空列表处理', 'precheck_read');
  pre.outlines = polys.filter(p => p && p.getState_Layer && p.getState_Layer() === 11).length;
}
if (pre.components || pre.pads || pre.lines || pre.vias || pre.outlines) {
  const r = refuse('目标 PCB 非空（器件/焊盘/走线/过孔/板框=' + JSON.stringify(pre) + '），拒绝同步', 'precheck');
  r.pre_counts = pre;
  return r;
}

// 导入（失败/抛错立即返回，不保存）
const out = baseResult();
out.pre_counts = pre;
out.projectUuid = projectUuid;
out.pcbUuid = pcb.uuid; out.pcbName = pcb.name; out.boardName = board ? board.name : null;
out.schematicUuid = schUuid || null;
out.import_attempted = true;
out.write_attempted = true;
let imported = null, importErr = null;
try { imported = await eda.pcb_Document.importChanges(undefined, true); } catch (e) { importErr = errText(e); }
out.imported = imported === true ? true : (imported === false ? false : null);
out.err = importErr;
if (importErr !== null || imported !== true) {
  out.ok = false; out.stage = 'import';
  out.reason = importErr !== null ? ('importChanges 抛错：' + importErr) : ('importChanges 未返回 true：' + String(imported));
  out.errors.push(out.reason);
  out.saved = false; out.save_attempted = false; out.saveAttempted = false;
  out.partial_write_possible = true;
  out.note = '同步导入失败：未执行保存；程序不做自动回滚，PCB 可能已部分变更，请重新读取/人工核查';
  try { out.state = await eda.dmt_Project.getReadyState(); } catch (e) {}
  return out;
}

// 等待工程就绪（超时立即失败返回，不保存）
let ready = false;
for (let i = 0; i < 40; i++) {
  await sleep(250);
  try { if ((await eda.dmt_Project.getReadyState()) === 'ready') { ready = true; break; } } catch (e) {}
}
if (!ready) {
  out.ok = false; out.stage = 'wait_timeout'; out.imported = true;
  out.reason = '同步后等待工程就绪超时（40×250ms）';
  out.errors.push(out.reason);
  out.saved = false; out.save_attempted = false; out.saveAttempted = false;
  out.partial_write_possible = true;
  out.note = '同步已导入但等待超时：未执行保存；不做自动回滚，PCB 可能已部分变更';
  try { out.state = await eda.dmt_Project.getReadyState(); } catch (e) {}
  return out;
}
await sleep(800);

// 保存（只有明确成功才 ok；失败返回结构化失败并标记已尝试保存）
out.save_attempted = true; out.saveAttempted = true;
let saveRaw = null, saveErr = null;
try { saveRaw = await eda.pcb_Document.save(); } catch (e) { saveErr = errText(e); }
const savedOk = (saveRaw === true) || (saveRaw !== null && typeof saveRaw === 'object' && saveRaw.ok === true);
out.saved = !!savedOk; out.saveErr = saveErr; out.imported = true;
if (!savedOk) {
  out.ok = false; out.stage = 'save';
  out.reason = saveErr !== null ? ('pcb_Document.save 抛错：' + saveErr) : ('pcb_Document.save 返回非真：' + String(saveRaw));
  out.errors.push(out.reason);
  out.partial_write_possible = true;
  out.note = '同步已导入但保存失败：不做自动回滚，PCB 可能已部分变更，请重新读取/人工核查';
  out.state = 'ready';
  return out;
}

// 保存后回读器件/焊盘（仅作结果摘要；返回非数组则判失败）
let comps = null, pads = null, postErr = null;
try {
  comps = strictList(await eda.pcb_PrimitiveComponent.getAll());
  pads = strictList(await eda.pcb_PrimitivePad.getAll());
  if (comps === null || pads === null) postErr = '保存后回读器件/焊盘返回非数组（components=' + (comps === null ? 'invalid' : comps.length) + ', pads=' + (pads === null ? 'invalid' : pads.length) + '）';
} catch (e) { postErr = '保存后回读器件/焊盘异常：' + errText(e); }
if (postErr !== null) {
  out.ok = false; out.stage = 'post_read'; out.reason = postErr; out.errors.push(postErr);
  out.partial_write_possible = false;
  out.note = '导入与保存已成功，但保存后回读失败，不能确认写入结果';
  out.state = 'ready';
  return out;
}
out.ok = true; out.stage = 'done'; out.imported = true; out.saved = true;
out.import_attempted = true; out.write_attempted = true; out.save_attempted = true;
out.componentCount = comps.length; out.padCount = pads.length;
out.partial_write_possible = false; out.state = 'ready';
return out;
