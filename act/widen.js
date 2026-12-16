// 在活着的 EDA 工程里把欠宽走线加宽到 IPC-2221 要求值 —— 这是真实改板，改完不保存。
// 用法：lceda-pro invoke --session <id> --code-file act/widen.js \
//        --args '{"targets":{"GND":12},"maxWidth":40,"pcbUuid":"<uuid>"}'
//
// 规则（V0.1.1）：
//   * 先对整批目标与上限做预检：目标值非法、超过 maxWidth、目标网络不存在
//     （板上找不到该网络的走线）、工程有多块板却未指定目标板，一律零写入。
//   * 预检通过后，只加宽「线宽 < 目标值」的走线；已有更宽的线不动，绝不缩窄。
//   * modify 前冻结原始标量；回读逐个核对 ID / 网络 / 层 / 有效宽度。
//     ID 消失或被拆分、网络或层不符、缺 lineWidth、部分写入，都不伪报成功；
//     部分写入保留实际变更（was / readBack / now）且计入 written；
//     ID 无法唯一还原时安全停止，不按几何猜测自动回退，也不对身份不符对象执行撤销。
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
// 写入前冻结原始标量（原值 / 网络 / 层 / 端点），之后不再信任可能被接口原地修改的对象。
const wanted = [];
const skippedNotNarrow = [];
for (const net of netList) {
  const target = targetNets[net];
  for (const idx of (linesByNet[net] || [])) {
    const l = lines[idx];
    const was = l.lineWidth;
    if (was < target - eps) {
      wanted.push({
        id: l.primitiveId, net: l.net, layer: l.layer, was,
        seg: [l.startX, l.startY, l.endX, l.endY], target,
      });
    } else {
      skippedNotNarrow.push({ id: l.primitiveId, net, layer: l.layer, was, target });
    }
  }
}

// ---------- 4) 逐段写入：尝试 / 实际改变 / 确认达标 / 无法确认 分开记录 ----------
const isNum = v => typeof v === 'number' && Number.isFinite(v);
const records = wanted.map(w => ({
  id: w.id, net: w.net, layer: w.layer, was: w.was, target: w.target,
  attempted: false, accepted: false, changed: false, confirmed: false,
  unverified: false, status: 'pending', readBack: null, err: null,
}));
const undo = [];
const failed = [];
const notCompleted = [];
const unverified = [];
const shrunk = [];

const markUnverified = (rec, task, msg, detail) => {
  rec.unverified = true;
  rec.status = 'unverified';
  rec.err = msg;
  const item = Object.assign({
    id: rec.id, net: rec.net, layer: rec.layer, was: rec.was, target: rec.target,
    task, err: msg,
  }, detail || {});
  unverified.push(item);
  notCompleted.push(Object.assign({}, item));
  failed.push({ id: rec.id, net: rec.net, layer: rec.layer, was: rec.was, target: rec.target,
                readBack: rec.readBack, err: msg });
};

for (let k = 0; k < wanted.length; k++) {
  const w = wanted[k];
  const rec = records[k];
  rec.attempted = true;
  let ret;
  try {
    ret = await eda.pcb_PrimitiveLine.modify(w.id, { lineWidth: w.target });
  } catch (e) {
    const msg = (e && (e.code || e.message)) || String(e);
    rec.unverified = true;
    rec.status = 'modify_failed';
    rec.err = msg;
    const item = { id: w.id, net: w.net, layer: w.layer, was: w.was, target: w.target, task: 'modify', err: msg };
    unverified.push(item);
    notCompleted.push(Object.assign({}, item));
    failed.push({ id: w.id, net: w.net, layer: w.layer, was: w.was, target: w.target, err: msg });
    continue;
  }
  if (ret === false) {
    const msg = 'modify 返回 false';
    rec.unverified = true;
    rec.status = 'modify_failed';
    rec.err = msg;
    const item = { id: w.id, net: w.net, layer: w.layer, was: w.was, target: w.target, task: 'modify', err: msg };
    unverified.push(item);
    notCompleted.push(Object.assign({}, item));
    failed.push({ id: w.id, net: w.net, layer: w.layer, was: w.was, target: w.target, err: msg });
    continue;
  }
  rec.accepted = true;
  // 注意：此处之后只用冻结的 rec / w 标量，不再读 w.line 或原始 lines 对象
}

// ---------- 5) 回读核对：画布才是真值，逐个核对 ID、网络、层、有效宽度 ----------
let stillNarrow = null;
let stillNarrowList = [];
let verifyError = null;
let after = null;
try {
  after = norm(await eda.pcb_PrimitiveLine.getAll());
} catch (e) {
  after = null;
  verifyError = (e && (e.code || e.message)) || String(e);
}

const acceptedRecs = records.filter(r => r.accepted);
if (verifyError !== null || after === null) {
  if (!verifyError) verifyError = 'getAll 未返回列表';
  for (const rec of acceptedRecs) {
    markUnverified(rec, 'verify', '写入后回读失败：' + verifyError +
      '；原始值 ' + rec.was + '，目标 ' + rec.target);
  }
} else {
  const list = Array.isArray(after) ? after : [];
  stillNarrowList = list.filter(l => l && targetNets[l.net] != null &&
    (isNum(l.lineWidth) ? l.lineWidth < targetNets[l.net] - eps : true));
  stillNarrow = stillNarrowList.length;
  for (const l of stillNarrowList) {
    if (!notCompleted.some(n => n.id === l.primitiveId)) {
      notCompleted.push({ id: l.primitiveId, net: l.net, was: null, target: targetNets[l.net],
                          task: 'verify', err: '写入后回读仍窄于目标值' });
    }
  }
  for (const rec of acceptedRecs) {
    const matches = list.filter(l => l && l.primitiveId === rec.id);
    if (matches.length === 0) {
      // ID 消失：无法唯一还原目标，安全停止，不按几何猜测自动回退
      markUnverified(rec, 'verify', '回读找不到目标图元（ID 已消失），无法确认写入结果；不猜几何、不自动回退');
      continue;
    }
    if (matches.length > 1) {
      markUnverified(rec, 'verify', '回读出现 ' + matches.length + ' 个同 ID 图元（疑似拆分），无法唯一确认；不自动回退');
      continue;
    }
    const cur = matches[0];
    if (cur.net !== rec.net) {
      markUnverified(rec, 'identity', '回读网络不一致：写入 ' + rec.net + '，回读 ' + cur.net +
        '（身份冲突，禁止确认完成，不对该对象执行撤销）');
      continue;
    }
    if (cur.layer !== rec.layer) {
      markUnverified(rec, 'identity', '回读层不一致：写入层 ' + rec.layer + '，回读层 ' + cur.layer +
        '（身份冲突，禁止确认完成）');
      continue;
    }
    if (!isNum(cur.lineWidth) || cur.lineWidth <= 0) {
      markUnverified(rec, 'verify', '回读缺少有效 lineWidth（' + JSON.stringify(cur.lineWidth) +
        '），字段不完整，拒绝判成功');
      continue;
    }
    rec.readBack = cur.lineWidth;
    if (cur.lineWidth < rec.was - eps) {
      shrunk.push({ id: rec.id, net: rec.net, layer: rec.layer, was: rec.was, now: cur.lineWidth });
      markUnverified(rec, 'shrunk', '回读线宽反而变窄：' + rec.was + ' -> ' + cur.lineWidth +
        '（异常；不自动回退，留待人工恢复）', { now: cur.lineWidth });
      continue;
    }
    if (cur.lineWidth < rec.target - eps) {
      if (Math.abs(cur.lineWidth - rec.was) <= eps) {
        markUnverified(rec, 'verify', 'modify 返回成功但回读线宽未变（仍为原值 ' + rec.was + '）');
        continue;
      }
      // 部分写入：确实改动了（回读 > 原值但 < 目标），必须保留实际变更与原值/回读值
      rec.changed = true;
      rec.status = 'partial';
      rec.unverified = true;
      const msg = '回读线宽未达到目标值（部分写入）：原值 ' + rec.was + '，目标 ' + rec.target +
        '，回读 ' + cur.lineWidth;
      rec.err = msg;
      const item = { id: rec.id, net: rec.net, layer: rec.layer, was: rec.was, target: rec.target,
                     task: 'verify', readBack: cur.lineWidth, err: msg };
      unverified.push(item);
      notCompleted.push(Object.assign({}, item));
      failed.push({ id: rec.id, net: rec.net, layer: rec.layer, was: rec.was, target: rec.target,
                    readBack: cur.lineWidth, err: msg });
      undo.push({ id: rec.id, net: rec.net, layer: rec.layer, was: rec.was, now: rec.target,
                  readBack: cur.lineWidth, verified: false, complete: false, seg: rec.seg });
      continue;
    }
    // 回读到有效宽度且 >= 目标：确认达标（目标 ID/网络/层均一致）
    rec.changed = true;
    rec.confirmed = true;
    rec.status = 'confirmed';
    undo.push({ id: rec.id, net: rec.net, layer: rec.layer, was: rec.was, now: rec.target,
                readBack: cur.lineWidth, verified: true, complete: true, seg: rec.seg });
  }
}

const perNetFinal = {};
for (const u of undo) {
  const p = perNetFinal[u.net] || (perNetFinal[u.net] = { segs: 0, from: u.was, to: u.now });
  p.segs++;
  if (u.was < p.from) p.from = u.was;
  if (!u.verified && u.readBack != null) p.to = Math.min(p.to, u.readBack);
}

const attemptedN = records.filter(r => r.attempted).length;
const acceptedN = records.filter(r => r.accepted).length;
const changedN = records.filter(r => r.changed).length;
const confirmedN = records.filter(r => r.confirmed).length;
const unverifiedN = records.filter(r => r.unverified).length;

const ok = unverifiedN === 0 && failed.length === 0 && notCompleted.length === 0 &&
           verifyError === null && shrunk.length === 0 && confirmedN === wanted.length;
return {
  ok,
  completed: ok,
  attempted: attemptedN,
  written: acceptedN,
  changed: changedN,
  confirmed: confirmedN,
  unverified: unverifiedN,
  errors: [],
  totalLines: lines.length,
  targetNets,
  maxWidth,
  planned: wanted.length,
  skippedNotNarrow: skippedNotNarrow.slice(0, 20),
  skippedNotNarrowCount: skippedNotNarrow.length,
  widened: confirmedN,
  failed: failed.length,
  failedDetail: failed.slice(0, 5),
  notCompleted,
  unverifiedDetail: unverified.slice(0, 10),
  records,
  perNet: perNetFinal,
  stillNarrow,
  stillNarrowSample: stillNarrowList.slice(0, 5).map(l => [l.net, l.lineWidth, l.layer]),
  verifyError,
  shrunk,
  undo,
};
