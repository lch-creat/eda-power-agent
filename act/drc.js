// 在 EDA 会话内跑一次 DRC，返回可比较的计数。
// 用法：lceda-pro invoke --session <id> --code-file act/drc.js
// 为什么不用 check(true,false,true)：那个模式返回的是「分组树」，顶层长度是类别数不是错误数，
// 直接拿 length 当"违规数"会少报一个数量级。这里用 checkDetailed 拿 totalCount。
const norm = x => (x && x.value) || x || [];
const wait = ms => new Promise(r => setTimeout(r, ms));

if (typeof eda === 'undefined') throw new Error('eda 未注入');

let state = null;
for (let i = 0; i < 40; i++) {
  try { state = await eda.dmt_Project.getReadyState(); } catch (e) { state = 'ERR'; }
  if (state === 'ready') break;
  await wait(250);
}
if (state !== 'ready') throw new Error('工程未就绪，state=' + state);

const pav = await eda.dmt_Pcb.getAllPcbsInfo();
let pcbs = norm(pav);
if (!pcbs.length) throw new Error('工程内没有 PCB');
const pcbUuid = pcbs[0].uuid || pcbs[0].pcbUuid;
const tabId = await eda.dmt_EditorControl.openDocument(pcbUuid);
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tabId))) throw new Error('PCB 文档未就绪');

let res = null, err = null;
try {
  res = await eda.pcb_Drc.checkDetailed({});
} catch (e) {
  // INCOMPLETE_RESULT：有规则检查失败，结果不可当通过用，但要如实回传
  err = (e && (e.code || e.message)) || String(e);
  res = e && e.result ? e.result : null;
}

const v = (res && res.violations) || [];
// 只留前 12 条明细做样本，避免把上百条塞回命令行
const sample = v.slice(0, 12).map(x => (typeof x === 'string' ? x : JSON.stringify(x)));

return {
  state: res && res.state,
  totalCount: res && typeof res.totalCount === 'number' ? res.totalCount : null,
  failedItems: res && res.failedItems,
  incomplete: !!err,
  err,
  sample,
};
