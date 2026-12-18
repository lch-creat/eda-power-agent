// VoltReach V0.4/V0.4.1：保存当前隔离 PCB 文档（只保存，不修改几何）
// 入参：projectUuid(必填), pcbUuid(必填)；精确目标，不回退首板。
const A = __ARGS__ || {};
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const strictList = (r) => Array.isArray(r) ? r : ((r && typeof r === 'object' && Array.isArray(r.value)) ? r.value : null);
function refuse(why) {
  return { ok: false, refused: true, reason: why, saved: false, err: why, docReady: false,
           projectUuid: A.projectUuid || null, pcbUuid: A.pcbUuid || null, state: null };
}
if (!A.projectUuid) return refuse('缺少 projectUuid，拒绝保存');
if (!A.pcbUuid) return refuse('缺少 pcbUuid，拒绝保存（禁止回退首板）');
let state = null;
for (let i = 0; i < 60; i++) {
  try { state = await eda.dmt_Project.getReadyState(); } catch (e) { state = 'ERR:' + e; }
  if (state === 'ready') break;
  await sleep(250);
}
if (state !== 'ready') return refuse('工程未就绪: ' + state);
const proj = await eda.dmt_Project.getCurrentProjectInfo();
const projectUuid = proj && (proj.uuid || proj.projectUuid);
if (projectUuid !== A.projectUuid) return refuse('工程 UUID 不符，拒绝保存：' + projectUuid);
let rawPcbs = null;
try { rawPcbs = await eda.dmt_Pcb.getAllPcbsInfo(); } catch (e) { return refuse('工程 PCB 列表读取异常：' + String((e && e.message) || e)); }
const pcbs = strictList(rawPcbs);
if (pcbs === null) return refuse('工程 PCB 列表返回非数组，拒绝保存');
if (pcbs.length !== 1) return refuse('工程内 PCB 不唯一（' + pcbs.length + ' 块），拒绝保存');
const pcb = pcbs.find(p => p.uuid === A.pcbUuid);
if (!pcb) return refuse('目标 PCB 不存在（uuid=' + A.pcbUuid + '），拒绝保存');
const tabId = await eda.dmt_EditorControl.openDocument(pcb.uuid);
const docReady = !!(tabId && await eda.dmt_EditorControl.waitForDocumentReady(tabId));
if (!docReady) return refuse('PCB 文档未就绪，拒绝保存');
let saved = false, err = null;
try { saved = !!(await eda.pcb_Document.save()); } catch (e) { err = String((e && e.message) || e); }
await sleep(700);
return { ok: saved && !err, saved, err, docReady, projectUuid, pcbUuid: pcb.uuid, state: await eda.dmt_Project.getReadyState() };
