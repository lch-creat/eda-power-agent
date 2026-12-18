// VoltReach V0.4/V0.4.1：通过官方 PCB_Document.importChanges 从原理图同步到 PCB（隔离工程，仅当前会话）
// 入参：projectUuid(必填), pcbUuid(必填), schUuid(可选)
// V0.4.1 保护：精确目标（不唯一/不匹配直接拒绝，不回退首板）；同步前只读检查目标为空，否则零写入拒绝。
const A = __ARGS__ || {};
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const norm = x => (x && x.value) || x || [];
const safe = async (fn) => { try { return { ok: true, value: await fn() }; } catch (e) { return { ok: false, err: String((e && e.message) || e), code: e && e.code }; } };

function refuse(why) {
  return { ok: false, refused: true, reason: why, imported: false, saved: false, projectUuid: A.projectUuid || null,
           pcbUuid: A.pcbUuid || null, state: null, guard: true };
}
if (!A.projectUuid) return refuse('缺少 projectUuid，拒绝同步');
if (!A.pcbUuid) return refuse('缺少 pcbUuid，拒绝同步（禁止回退首板）');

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
if (projectUuid !== A.projectUuid) return refuse('工程 UUID 不符，拒绝同步：' + projectUuid);
const boards = norm(await eda.dmt_Board.getAllBoardsInfo());
const pcbs = norm(await eda.dmt_Pcb.getAllPcbsInfo());
if (!pcbs.length) return refuse('工程内没有 PCB');
if (pcbs.length !== 1) return refuse('工程内 PCB 不唯一（' + pcbs.length + ' 块），拒绝同步');
const pcb = pcbs.find(p => p.uuid === A.pcbUuid);
if (!pcb) return refuse('目标 PCB 不存在（uuid=' + A.pcbUuid + '），拒绝同步');
const board = boards.find(b => b.pcb && b.pcb.uuid === pcb.uuid) || null;
const schUuid = A.schUuid || (board && board.schematic && board.schematic.uuid) || undefined;
const tabId = await eda.dmt_EditorControl.openDocument(pcb.uuid);
if (!tabId || !(await eda.dmt_EditorControl.waitForDocumentReady(tabId))) return refuse('PCB 文档未就绪');

// 同步前只读检查：PCB 必须全空（器件/焊盘/走线/过孔/层11板框）
const pre = {
  components: norm(await eda.pcb_PrimitiveComponent.getAll()).length,
  pads: norm(await eda.pcb_PrimitivePad.getAll()).length,
  lines: norm(await eda.pcb_PrimitiveLine.getAll()).length,
  vias: norm(await eda.pcb_PrimitiveVia.getAll()).length,
  outlines: norm(await eda.pcb_PrimitivePolyline.getAll()).filter(p => p.getState_Layer() === 11).length,
};
if (pre.components || pre.pads || pre.lines || pre.vias || pre.outlines) {
  const r = refuse('目标 PCB 非空（器件/焊盘/走线/过孔/板框=' + JSON.stringify(pre) + '），拒绝同步');
  r.pre_counts = pre;
  return r;
}

let imported = null, err = null;
try {
  imported = await eda.pcb_Document.importChanges(undefined, true);
} catch (e) {
  err = String((e && e.message) || e);
}
for (let i = 0; i < 40; i++) {
  await sleep(250);
  try { const s = await eda.dmt_Project.getReadyState(); if (s === 'ready') break; } catch (e) {}
}
await sleep(800);
let saved = null, saveErr = null;
try { saved = !!(await eda.pcb_Document.save()); } catch (e) { saveErr = String((e && e.message) || e); }
const comps = norm(await eda.pcb_PrimitiveComponent.getAll());
const pads = norm(await eda.pcb_PrimitivePad.getAll());
return {
  ok: err === null && imported === true, imported, err, saved, saveErr, state: await eda.dmt_Project.getReadyState(),
  projectUuid, pcbUuid: pcb.uuid, pcbName: pcb.name, boardName: board ? board.name : null,
  schematicUuid: schUuid || null, componentCount: comps.length, padCount: pads.length, pre_counts: pre,
};
