// 在活着的 EDA 工程里把欠宽走线加宽到 IPC-2221 要求值 —— 这是真实改板，改完不保存。
// 用法：lceda-pro invoke --session <id> --code-file act/widen.js --args '{"targets":{"GND":12}}'
//
// 只动「线宽 < 目标值」的走线（最小改动原则），并把每段的原始线宽连同 primitiveId 回传，
// 供 Python 写成 undo 清单：改坏了能逐段改回去，而不是靠工程副本猜。
const a = (typeof __CLI__ !== 'undefined' && __CLI__.args) || {};
const targets = a.targets || {};
const maxWidth = typeof a.maxWidth === 'number' ? a.maxWidth : 40;
const nets = Object.keys(targets);
if (!nets.length) throw new Error('未给 targets，例：{"targets":{"GND":12}}');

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

const pcbs = norm(await eda.dmt_Pcb.getAllPcbsInfo());
if (!pcbs.length) throw new Error('工程内没有 PCB');
const pcbUuid = pcbs[0].uuid || pcbs[0].pcbUuid;
const tabId = await eda.dmt_EditorControl.openDocument(pcbUuid);
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tabId))) throw new Error('PCB 文档未就绪');

const lines = norm(await eda.pcb_PrimitiveLine.getAll());
const wanted = lines.filter(l => targets[l.net] != null && l.lineWidth < targets[l.net] - 1e-9);

const undo = [];
const failed = [];
const perNet = {};
for (const w of wanted) {
  const target = Math.min(targets[w.net], maxWidth);
  try {
    await eda.pcb_PrimitiveLine.modify(w.primitiveId, { lineWidth: target });
    undo.push({ id: w.primitiveId, net: w.net, layer: w.layer, was: w.lineWidth, now: target,
                seg: [w.startX, w.startY, w.endX, w.endY] });
    const k = w.net;
    perNet[k] = perNet[k] || { segs: 0, from: w.lineWidth, to: target };
    perNet[k].segs++;
    if (w.lineWidth < perNet[k].from) perNet[k].from = w.lineWidth;
  } catch (e) {
    failed.push({ id: w.primitiveId, net: w.net, err: (e && (e.code || e.message)) || String(e) });
  }
}

// 关键：modify 返回后画布才是真值，必须重新 getAll 一遍核对，不能信自己传进去的数
const after = norm(await eda.pcb_PrimitiveLine.getAll());
const stillNarrow = after.filter(l => targets[l.net] != null && l.lineWidth < targets[l.net] - 1e-9);

return {
  totalLines: lines.length,
  targetNets: targets,
  widened: undo.length,
  failed: failed.length,
  failedDetail: failed.slice(0, 5),
  perNet,
  stillNarrow: stillNarrow.length,
  stillNarrowSample: stillNarrow.slice(0, 5).map(l => [l.net, l.lineWidth, l.layer]),
  undo,
};
