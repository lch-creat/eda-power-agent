// VoltReach V0.8：按原始图元 ID 在隔离工程副本中执行局部加宽（不整网加宽，不缩窄，不新增/删除图元）。
// 入参 A = {projectUuid, pcbUuid, edits:[{id, net, layer, from, target}], maxWidthMil, injectFailAtEdit}
//   * 写入前逐项核对：工程/PCB 身份精确匹配、工程内 PCB 唯一、图元 ID 存在且唯一、net/layer/from 与画布一致、
//     target > from（绝不缩窄）、target <= maxWidthMil；任一不符 -> 零写入拒绝（refused=true, zero_write=true）。
//   * 逐段 modify({lineWidth: target})，每次 modify 后立即回读该图元核对 ID/net/layer/线宽；不窥改其它图元。
//   * injectFailAtEdit（测试钩子，1 起）：写完前 injectFailAtEdit-1 段后，在下一段写入前抛模拟异常并停止；
//     已写段保留（injected_failure=true, 明确标记为模拟故障，不是 DRC/电气违规），不做自动回滚。
const A = __ARGS__ || {};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const errText = (e) => String((e && e.message) || e);
const strictList = (r) => Array.isArray(r) ? r : ((r && typeof r === 'object' && Array.isArray(r.value)) ? r.value : null);
const close = (x, y, t) => typeof x === 'number' && typeof y === 'number' && Math.abs(x - y) <= (t || 1e-6);

function baseOut() {
  return {
    ok: false, refused: false, zero_write: false, injected_failure: false, simulated_fault: false,
    stage: 'init', reason: null, errors: [],
    projectUuid: A.projectUuid || null, pcbUuid: A.pcbUuid || null, projectMatched: false, pcbUnique: null,
    planned: Array.isArray(A.edits) ? A.edits.length : 0,
    applied: [], failedEdit: null, attempts: 0, readbackAll: null, docReady: false, savedByThisScript: false,
    note: '仅按原始图元 ID 局部加宽，不改其它图元、不删除/不新增；本脚本不保存，保存由独立步骤执行',
  };
}
function stop(out, stage, reason, code) {
  out.ok = false; out.stage = stage; out.reason = reason; out.code = code || null;
  out.errors.push(reason);
  return out;
}
function refuseA(stage, reason, code) {
  const o = baseOut(); o.refused = true; o.zero_write = true; o.attempts = 0;
  return stop(o, stage, reason, code);
}

// ---------- 0) 入参预检（尚未接触 EDA） ----------
const edits = Array.isArray(A.edits) ? A.edits : null;
if (!A.projectUuid || !A.pcbUuid) return refuseA('args', '缺少 projectUuid 或 pcbUuid，拒绝写入', 'ARGS');
if (!edits || !edits.length) return refuseA('args', 'edits 为空，拒绝写入', 'ARGS');
const maxW = (typeof A.maxWidthMil === 'number' && Number.isFinite(A.maxWidthMil) && A.maxWidthMil > 0) ? A.maxWidthMil : null;
if (A.maxWidthMil !== undefined && maxW === null) return refuseA('args', 'maxWidthMil 非法，拒绝写入', 'ARGS');
const seenIds = new Set();
for (let i = 0; i < edits.length; i++) {
  const e = edits[i] || {};
  if (typeof e.id !== 'string' || !e.id) return refuseA('args', '第 ' + (i + 1) + ' 项缺少图元 ID，拒绝写入', 'ARGS');
  if (seenIds.has(e.id)) return refuseA('args', '图元 ID 重复出现：' + e.id + '，拒绝写入', 'DUPLICATE');
  seenIds.add(e.id);
  if (!(typeof e.from === 'number' && typeof e.target === 'number' && Number.isFinite(e.from) && Number.isFinite(e.target) && e.target > e.from)) {
    return refuseA('args', '图元 ' + e.id + ' 目标宽度非有限数或不大于原宽（禁止缩窄），拒绝写入', 'WIDTH');
  }
  if (maxW !== null && e.target > maxW + 1e-9) return refuseA('args', '图元 ' + e.id + ' 目标 ' + e.target + ' 超过上限 ' + maxW + '，拒绝写入', 'MAX_WIDTH');
}

// ---------- 1) 工程/PCB 身份预检 ----------
let state = null;
for (let i = 0; i < 80; i++) {
  try { state = await eda.dmt_Project.getReadyState(); } catch (e) { state = 'ERR:' + errText(e); }
  if (state === 'ready') break;
  await sleep(250);
}
if (state !== 'ready') return refuseA('project_not_ready', '工程未就绪：' + state, 'NOT_READY');
const proj = await eda.dmt_Project.getCurrentProjectInfo();
const projectUuid = proj && (proj.uuid || proj.projectUuid);
if (projectUuid !== A.projectUuid) return refuseA('identity', '工程 UUID 不符，拒绝写入：' + projectUuid, 'PROJECT_MISMATCH');
let pcbs = null;
try { pcbs = strictList(await eda.dmt_Pcb.getAllPcbsInfo()); } catch (e) { pcbs = null; }
if (pcbs === null) return refuseA('pcbs_read', '工程 PCB 列表读取失败，拒绝写入', 'PCB_READ');
if (pcbs.length !== 1) return refuseA('pcb_unique', '工程内 PCB 不唯一（' + pcbs.length + ' 块），拒绝写入：' + JSON.stringify(pcbs.map((p) => p && p.uuid)), 'PCB_NOT_UNIQUE');
const pcb = pcbs.find((p) => p && p.uuid === A.pcbUuid);
if (!pcb) return refuseA('pcb_identity', '目标 PCB 不存在或 UUID 不符（' + A.pcbUuid + '），拒绝写入', 'PCB_MISMATCH');
const out = baseOut();
out.projectMatched = true; out.pcbUnique = 1;
const tabId = await eda.dmt_EditorControl.openDocument(pcb.uuid);
out.docReady = !!(tabId && await eda.dmt_EditorControl.waitForDocumentReady(tabId));
if (!out.docReady) return stop(out, 'doc_not_ready', 'PCB 文档未就绪，拒绝写入', 'DOC');
await sleep(300);

// ---------- 2) 画布现状预检（全部通过前不调用任何 modify/create/delete） ----------
let lines = null;
try { lines = strictList(await eda.pcb_PrimitiveLine.getAll()); } catch (e) { lines = null; }
if (lines === null) return refuseA('lines_read', '读取走线失败，拒绝写入', 'LINES_READ');
const byId = new Map();
const dup = new Set();
for (const l of lines) {
  const id = l.getState_PrimitiveId();
  if (byId.has(id)) dup.add(id);
  byId.set(id, l);
}
for (let i = 0; i < edits.length; i++) {
  const e = edits[i];
  if (dup.has(e.id)) return refuseA('duplicate_on_canvas', '画布上图元 ID 不唯一：' + e.id, 'DUPLICATE');
  const l = byId.get(e.id);
  if (!l) return refuseA('missing', '画布上找不到图元 ID ' + e.id + '，拒绝写入', 'MISSING');
  const cur = { net: l.getState_Net(), layer: l.getState_Layer(), width: l.getState_LineWidth(), locked: l.getState_PrimitiveLock ? l.getState_PrimitiveLock() : null };
  if (cur.net !== e.net || cur.layer !== e.layer) return refuseA('mismatch', '图元 ' + e.id + ' 的 net/layer 与计划不符：画布 ' + cur.net + '/' + cur.layer + ' vs 计划 ' + e.net + '/' + e.layer, 'MISMATCH');
  if (!close(cur.width, e.from, 1e-6)) return refuseA('width_mismatch', '图元 ' + e.id + ' 当前宽度 ' + cur.width + ' 与计划原宽 ' + e.from + ' 不符，拒绝写入', 'WIDTH_MISMATCH');
  if (cur.locked === true) return refuseA('locked', '图元 ' + e.id + ' 处于锁定状态，拒绝写入', 'LOCKED');
}

// ---------- 3) 逐段局部加宽 + 即时回读 ----------
const injectAt = (typeof A.injectFailAtEdit === 'number' && Number.isInteger(A.injectFailAtEdit) && A.injectFailAtEdit >= 1) ? A.injectFailAtEdit : null;
for (let i = 0; i < edits.length; i++) {
  const e = edits[i];
  if (injectAt !== null && (i + 1) === injectAt) {
    out.ok = false; out.stage = 'injected_fault'; out.injected_failure = true; out.simulated_fault = true;
    out.zero_write = out.applied.length === 0; // 本次调用未执行任何写入（前序调用已写入的段不属本次）
    out.reason = '测试钩子注入的模拟异常：在第 ' + (i + 1) + ' 项（图元 ' + e.id + '）写入前停止；已写 ' + out.applied.length + ' 项保留在画布，未自动回滚；非 DRC/电气违规';
    out.failedEdit = { index: i + 1, id: e.id, net: e.net, layer: e.layer, from: e.from, target: e.target };
    out.errors.push(out.reason);
    return out;
  }
  out.attempts++;
  let modErr = null;
  try { await eda.pcb_PrimitiveLine.modify(e.id, { lineWidth: e.target }); } catch (err) { modErr = errText(err); }
  let got = null;
  try { got = await eda.pcb_PrimitiveLine.get(e.id); } catch (err) { got = null; }
  const rb = got ? { id: got.getState_PrimitiveId(), net: got.getState_Net(), layer: got.getState_Layer(), width: got.getState_LineWidth(), locked: got.getState_PrimitiveLock ? got.getState_PrimitiveLock() : null } : null;
  const verified = !modErr && rb && rb.id === e.id && rb.net === e.net && rb.layer === e.layer && close(rb.width, e.target, 1e-6);
  out.applied.push({ index: i + 1, id: e.id, net: e.net, layer: e.layer, from: e.from, target: e.target, readback: rb, verified: !!verified });
  if (!verified) {
    out.ok = false; out.stage = 'modify_or_readback'; out.failedEdit = { index: i + 1, id: e.id, net: e.net, layer: e.layer, from: e.from, target: e.target };
    out.reason = '第 ' + (i + 1) + ' 项局部加宽未通过回读核对（modifyErr=' + modErr + ', readback=' + JSON.stringify(rb) + '）；已写项保留，未自动回滚';
    out.errors.push(out.reason);
    return out;
  }
  await sleep(120);
}

// ---------- 4) 全量回读（只读，供独立核对） ----------
let after = null;
try { after = strictList(await eda.pcb_PrimitiveLine.getAll()); } catch (e) { after = null; }
if (after === null) {
  out.ok = false; out.stage = 'post_read'; out.reason = '全部写入后回读走线失败，不能确认结果';
  out.errors.push(out.reason);
  return out;
}
out.readbackAll = after.map((l) => ({
  id: l.getState_PrimitiveId(), net: l.getState_Net(), layer: l.getState_Layer(),
  x1: l.getState_StartX(), y1: l.getState_StartY(), x2: l.getState_EndX(), y2: l.getState_EndY(),
  width: l.getState_LineWidth(), locked: l.getState_PrimitiveLock ? l.getState_PrimitiveLock() : null,
}));
out.ok = true; out.stage = 'applied';
out.zero_write = false;
return out;
