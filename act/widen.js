// 在活着的 EDA 工程里把欠宽走线加宽到 IPC-2221 要求值 —— 这是真实改板，改完不保存。
// 用法：lceda-pro invoke --session <id> --code-file act/widen.js \
//        --args '{"targets":{"GND":12},"maxWidth":40,"pcbUuid":"<uuid>"}'
//
// 规则（V0.1）：
//   * 先对整批目标与上限做预检：目标值非法、超过 maxWidth、目标网络不存在
//     （板上找不到该网络的走线）、工程有多块板却未指定目标板，一律零写入。
//   * 预检通过后，只加宽「线宽 < 目标值」的走线；已有更宽的线不动，绝不缩窄。
//   * modify 抛错或返回 false 时如实记入 failed / notCompleted，不伪报成功；
//     成功写入的对象记在 undo 里供 Python 生成回滚清单。
const a = (typeof __CLI__ !== 'undefined' && __CLI__.args) || {};
const targetNets = (a.targets && typeof a.targets === 'object' && !Array.isArray(a.targets)) ? a.targets : {};
const maxWidthRaw = a.maxWidth === undefined ? 40 : a.maxWidth;
const eps = 1e-9;
const norm = x => (x && x.value) || x || [];
const wait = ms => new Promise(r => setTimeout(r, ms));

const errors = [];
const err = (code, field, message) => errors.push({ code, field, message });

function preflightReport(totalLines, extra) {
  return Object.assign({
    ok: false,
    completed: false,
    rejectedAt: 'preflight',
    written: 0,
    errors,
    totalLines,
    targetNets,
    maxWidth: maxWidthRaw,
    planned: 0,
    widened: 0,
    failed: 0,
    failedDetail: [],
    notCompleted: [],
    perNet: {},
    stillNarrow: null,
    stillNarrowSample: [],
    undo: [],
  }, extra || {});
}

// ---------- 1) 参数与上限预检（尚未接触 EDA 写入接口） ----------
if (!Number.isFinite(maxWidthRaw) || maxWidthRaw <= 0) {
  err('INVALID_MAX_WIDTH', 'maxWidth', '上限必须是有限正数，收到 ' + JSON.stringify(a.maxWidth));
}
const maxWidth = Number.isFinite(maxWidthRaw) && maxWidthRaw > 0 ? maxWidthRaw : null;

const netList = Object.keys(targetNets);
if (!netList.length) err('EMPTY_TARGETS', 'targets', '未给 targets，例：{"targets":{"GND":12}}');
for (const net of netList) {
  const v = targetNets[net];
  if (typeof v !== 'number' || !Number.isFinite(v) || v <= 0) {
    err('INVALID_TARGET', 'targets.' + net, '目标线宽必须是有限正数，收到 ' + JSON.stringify(v));
  } else if (maxWidth !== null && v > maxWidth + eps) {
    err('OVER_MAX_WIDTH', 'targets.' + net,
        '目标 ' + v + ' mil 超过上限 ' + maxWidth + ' mil，禁止写入（不会自动截断为上限）');
  }
}

if (errors.length) return preflightReport(0);

// ---------- 2) 工程 / 目标板预检 ----------
if (typeof eda === 'undefined') throw new Error('eda 未注入');

let state = null;
for (let i = 0; i < 40; i++) {
  try { state = await eda.dmt_Project.getReadyState(); } catch (e) { state = 'ERR'; }
  if (state === 'ready') break;
  await wait(250);
}
if (state !== 'ready') {
  err('PROJECT_NOT_READY', 'eda.dmt_Project.getReadyState', '工程未就绪，state=' + state);
  return preflightReport(0);
}

const pcbs = norm(await eda.dmt_Pcb.getAllPcbsInfo());
if (!pcbs.length) {
  err('NO_PCB', 'eda.dmt_Pcb.getAllPcbsInfo', '工程内没有 PCB');
  return preflightReport(0);
}
if (pcbs.length > 1) {
  const hasSel = a.pcbUuid !== undefined || a.pcbIndex !== undefined || a.board !== undefined;
  if (!hasSel) {
    err('MULTI_PCB_UNSPECIFIED', 'pcbUuid',
        '工程内有 ' + pcbs.length + ' 块 PCB，必须指定目标板（pcbUuid 或 pcbIndex），本次不写入');
    return preflightReport(0);
  }
}
let pcb = pcbs[0];
if (a.pcbUuid !== undefined) {
  pcb = pcbs.find(p => (p.uuid || p.pcbUuid) === a.pcbUuid);
  if (!pcb) {
    err('BOARD_NOT_FOUND', 'pcbUuid', '未找到 uuId=' + JSON.stringify(a.pcbUuid) + ' 的 PCB');
    return preflightReport(0);
  }
} else if (a.pcbIndex !== undefined) {
  if (!Number.isInteger(a.pcbIndex) || a.pcbIndex < 0 || a.pcbIndex >= pcbs.length) {
    err('BOARD_NOT_FOUND', 'pcbIndex', 'pcbIndex 越界：' + JSON.stringify(a.pcbIndex) + '（共 ' + pcbs.length + ' 块）');
    return preflightReport(0);
  }
  pcb = pcbs[a.pcbIndex];
} else if (a.board !== undefined) {
  if (typeof a.board === 'number' && Number.isInteger(a.board) && a.board >= 0 && a.board < pcbs.length) {
    pcb = pcbs[a.board];
  } else {
    const hit = pcbs.find(p => (p.uuid || p.pcbUuid) === a.board);
    if (!hit) {
      err('BOARD_NOT_FOUND', 'board', '未找到指定板：' + JSON.stringify(a.board));
      return preflightReport(0);
    }
    pcb = hit;
  }
}
const pcbUuid = pcb.uuid || pcb.pcbUuid;
if (!pcbUuid) {
  err('BOARD_NOT_FOUND', 'pcbUuid', '目标 PCB 没有 uuid');
  return preflightReport(0);
}

const tabId = await eda.dmt_EditorControl.openDocument(pcbUuid);
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tabId))) {
  err('DOCUMENT_NOT_READY', 'eda.dmt_EditorControl.waitForDocumentReady', 'PCB 文档未就绪');
  return preflightReport(0);
}

// ---------- 3) 走线整批预检 ----------
const lines = norm(await eda.pcb_PrimitiveLine.getAll());
const linesByNet = {};
for (let i = 0; i < lines.length; i++) {
  const l = lines[i];
  const k = l.net;
  (linesByNet[k] = linesByNet[k] || []).push(i);
}

for (const net of netList) {
  if (!linesByNet[net] || !linesByNet[net].length) {
    err('NET_NOT_FOUND', 'targets.' + net, '目标网络在板上没有走线：' + JSON.stringify(net));
  }
}

for (const net of netList) {
  for (const idx of (linesByNet[net] || [])) {
    const w = lines[idx].lineWidth;
    if (typeof w !== 'number' || !Number.isFinite(w) || w <= 0) {
      err('INVALID_LINE_WIDTH', 'lines[' + idx + '].lineWidth',
          '网络 ' + net + ' 的走线线宽非法：' + JSON.stringify(w));
    }
  }
}

if (errors.length) {
  return preflightReport(lines.length, {
    linesByNet: Object.fromEntries(netList.map(n => [n, (linesByNet[n] || []).length])),
  });
}

// 只有严格窄于目标值的线进入写入队列；等于或宽于目标值的线保持原样（不缩窄）。
const wanted = [];
const skippedNotNarrow = [];
for (const net of netList) {
  const target = targetNets[net];
  for (const idx of (linesByNet[net] || [])) {
    const l = lines[idx];
    if (l.lineWidth < target - eps) {
      wanted.push({ line: l, target });
    } else {
      skippedNotNarrow.push({ id: l.primitiveId, net, layer: l.layer, was: l.lineWidth, target });
    }
  }
}

// ---------- 4) 逐段写入：单段失败如实记录，不中断其余项也不伪报成功 ----------
const undo = [];
const failed = [];
const notCompleted = [];
for (const { line: w, target } of wanted) {
  let ret;
  try {
    ret = await eda.pcb_PrimitiveLine.modify(w.primitiveId, { lineWidth: target });
  } catch (e) {
    const msg = (e && (e.code || e.message)) || String(e);
    failed.push({ id: w.primitiveId, net: w.net, was: w.lineWidth, target, err: msg });
    notCompleted.push({ id: w.primitiveId, net: w.net, was: w.lineWidth, target, task: 'modify', err: msg });
    continue;
  }
  if (ret === false) {
    const msg = 'modify 返回 false';
    failed.push({ id: w.primitiveId, net: w.net, was: w.lineWidth, target, err: msg });
    notCompleted.push({ id: w.primitiveId, net: w.net, was: w.lineWidth, target, task: 'modify', err: msg });
    continue;
  }
  undo.push({ id: w.primitiveId, net: w.net, layer: w.layer, was: w.lineWidth, now: target,
              seg: [w.startX, w.startY, w.endX, w.endY] });
}

// ---------- 5) 回读核对：画布才是真值，不能只信传给 modify 的数 ----------
let stillNarrow = null;
let verifyError = null;
let after = null;
const shrunk = [];
try {
  after = norm(await eda.pcb_PrimitiveLine.getAll());
  const narrow = after.filter(l => targetNets[l.net] != null && l.lineWidth < targetNets[l.net] - eps);
  stillNarrow = narrow.length;
  for (const l of narrow) {
    if (!notCompleted.some(n => n.id === l.primitiveId)) {
      notCompleted.push({ id: l.primitiveId, net: l.net, was: null, target: targetNets[l.net],
                          task: 'verify', err: '写入后回读仍窄于目标值' });
    }
  }
  // 任何一条被改窄（小于原线宽）都属异常，必须报出
  for (const u of undo) {
    const cur = after.find(l => l.primitiveId === u.id);
    if (cur && cur.lineWidth < u.was - eps) {
      shrunk.push({ id: u.id, net: u.net, was: u.was, now: cur.lineWidth });
      notCompleted.push({ id: u.id, net: u.net, was: u.was, target: u.now, task: 'shrunk',
                          err: '回读发现线宽反而变窄：' + u.was + ' -> ' + cur.lineWidth });
    }
  }
  // 成功写入的 undo 若回读发现没有变宽，不能算完成
  for (const u of undo.slice()) {
    const cur = after.find(l => l.primitiveId === u.id);
    if (cur && cur.lineWidth < u.now - eps) {
      const i = undo.indexOf(u);
      if (i >= 0) undo.splice(i, 1);
      failed.push({ id: u.id, net: u.net, was: u.was, target: u.now, err: '回读线宽未达到目标值：' + cur.lineWidth });
      notCompleted.push({ id: u.id, net: u.net, was: u.was, target: u.now, task: 'verify',
                          err: '回读线宽未达到目标值：' + cur.lineWidth });
    }
  }
} catch (e) {
  verifyError = (e && (e.code || e.message)) || String(e);
  notCompleted.push({ id: null, net: null, task: 'verify', err: '写入后回读失败：' + verifyError });
}

const perNetFinal = {};
for (const u of undo) {
  const p = perNetFinal[u.net] || (perNetFinal[u.net] = { segs: 0, from: u.was, to: u.now });
  p.segs++;
  if (u.was < p.from) p.from = u.was;
}

const ok = failed.length === 0 && notCompleted.length === 0 && verifyError === null && shrunk.length === 0;
return {
  ok,
  completed: ok,
  written: undo.length,
  errors: [],
  totalLines: lines.length,
  targetNets,
  maxWidth,
  planned: wanted.length,
  skippedNotNarrow: skippedNotNarrow.slice(0, 20),
  skippedNotNarrowCount: skippedNotNarrow.length,
  widened: undo.length,
  failed: failed.length,
  failedDetail: failed.slice(0, 5),
  notCompleted,
  perNet: perNetFinal,
  stillNarrow,
  stillNarrowSample: after
    ? after.filter(l => targetNets[l.net] != null && l.lineWidth < targetNets[l.net] - eps)
           .slice(0, 5).map(l => [l.net, l.lineWidth, l.layer])
    : [],
  verifyError,
  shrunk,
  undo,
};
