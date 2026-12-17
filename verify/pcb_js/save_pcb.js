// VoltReach V0.4：保存当前隔离 PCB 文档（只保存，不修改几何）
const A = __ARGS__ || {};
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
let state = null;
for (let i = 0; i < 60; i++) {
  try { state = await eda.dmt_Project.getReadyState(); } catch (e) { state = 'ERR:' + e; }
  if (state === 'ready') break;
  await sleep(250);
}
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const arr = (pcbs && pcbs.value) || pcbs || [];
const pcb = arr.find(p => p.uuid === A.pcbUuid) || arr[0];
if (!pcb) return { ok: false, err: 'no pcb' };
const tabId = await eda.dmt_EditorControl.openDocument(pcb.uuid);
const docReady = !!(tabId && await eda.dmt_EditorControl.waitForDocumentReady(tabId));
let saved = false, err = null;
try { saved = !!(await eda.pcb_Document.save()); } catch (e) { err = String((e && e.message) || e); }
await sleep(700);
return { ok: saved && !err, saved, err, docReady, pcbUuid: pcb.uuid, state: await eda.dmt_Project.getReadyState() };
