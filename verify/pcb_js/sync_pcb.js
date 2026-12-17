// VoltReach V0.4：通过官方 PCB_Document.importChanges 从原理图同步到 PCB（隔离工程，仅当前会话）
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
if (A.projectUuid && projectUuid !== A.projectUuid) throw new Error('工程 UUID 不符，拒绝同步：' + projectUuid);
const boards = norm(await eda.dmt_Board.getAllBoardsInfo());
const pcbs = norm(await eda.dmt_Pcb.getAllPcbsInfo());
if (!pcbs.length) throw new Error('工程内没有 PCB');
const pcb = pcbs.find(p => p.uuid === A.pcbUuid) || pcbs[0];
const board = boards.find(b => b.pcb && b.pcb.uuid === pcb.uuid) || boards[0] || null;
const schUuid = A.schUuid || (board && board.schematic && board.schematic.uuid) || undefined;
const tabId = await eda.dmt_EditorControl.openDocument(pcb.uuid);
if (!tabId || !(await eda.dmt_EditorControl.waitForDocumentReady(tabId))) throw new Error('PCB 文档未就绪');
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
  schematicUuid: schUuid || null, componentCount: comps.length, padCount: pads.length,
};
