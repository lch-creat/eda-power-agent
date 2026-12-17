// VoltReach V0.3 原理图写入脚本（由 verify/sch_gen.py 注入 const __ARGS__ = {...}; 后经 --code-file 执行）
// 全程结构化数据驱动：位置/属性来自 plan；引脚坐标用 sch_SourcePin.getGeometry 实际回读；
// 导线端点由实际引脚坐标解析；不读取图片、不调用视觉模型。

const A = __ARGS__;
const P = A.projectId, S = A.schematicName, PG = A.pageName;
const ctx = { projectId: P, schematicName: S, pageName: PG };
const LIB = A.libraryUuid;
const OUT = A.stageDir; // 以 / 结尾的 ASCII 暂存目录

const sleep = (ms) => new Promise(r => eda.sys_Timer.setTimeoutTimer('v03w' + Math.random(), ms, r));
// 统一调用入口：EDA 不同接口有的返回裸值、有的返回 {ok,value}/{ok:false,error} 信封，这里统一归一为 {ok,value}/{ok,error}
const call = async (fn) => {
  try {
    let r = await fn();
    for (let i = 0; i < 5; i++) {
      if (r && typeof r === 'object' && !Array.isArray(r) && r.ok === true && 'value' in r) {
        const ks = Object.keys(r);
        if (ks.every(k => k === 'ok' || k === 'value')) { r = r.value; continue; }
      }
      break;
    }
    if (r && typeof r === 'object' && !Array.isArray(r) && r.ok === false) return { ok: false, error: r.error || r };
    return { ok: true, value: r };
  } catch (e) { return { ok: false, thrown: String((e && e.message) || e), code: e && e.code }; }
};
const asText = (v) => (typeof v === 'string' ? v : (v == null ? '' : JSON.stringify(v)));
const log = [];
function note(step, info) { log.push({ step, info }); }

const out = {
  ok: false, stage: 'start', log,
  project: null, page: null, placed: [], pinGeometry: {}, wiresRealized: [],
  netLabels: [], texts: [], noConnects: [], rollback: null, preSave: null, save: null, errors: [],
};
const cleanup = { wires: [], labels: [], texts: [], comps: [] };

async function doRollback(reason) {
  out.errors.push(reason);
  const rb = { wiresRemoved: [], labelsRemoved: [], textsRemoved: [], compsRemoved: [], errors: [] };
  for (const pid of cleanup.wires.reverse()) {
    const r = await call(() => eda.sch_SourcePrimitiveWire.remove({ ...ctx, primitiveId: pid }));
    if (r.ok) rb.wiresRemoved.push(pid); else rb.errors.push('wire ' + pid + ': ' + JSON.stringify(r.error || r));
  }
  for (const pid of cleanup.labels.reverse()) {
    const r = await call(() => eda.sch_SourcePrimitiveAttribute.removeNetLabel({ ...ctx, primitiveId: pid }));
    if (r.ok) rb.labelsRemoved.push(pid); else rb.errors.push('label ' + pid + ': ' + JSON.stringify(r.error || r));
  }
  for (const pid of cleanup.texts.reverse()) {
    const r = await call(() => eda.sch_SourcePrimitiveText.remove({ ...ctx, primitiveId: pid }));
    if (r.ok) rb.textsRemoved.push(pid); else rb.errors.push('text ' + pid + ': ' + JSON.stringify(r.error || r));
  }
  for (const pid of cleanup.comps.reverse()) {
    const r = await call(() => eda.sch_SourcePrimitiveComponent.remove({ ...ctx, primitiveId: pid }));
    if (r.ok) rb.compsRemoved.push(pid); else rb.errors.push('comp ' + pid + ': ' + JSON.stringify(r.error || r));
  }
  out.rollback = rb;
  out.stage = 'rolled_back';
  return out;
}

// 1) 工程校验
out.stage = 'project_check';
const cur = await call(() => eda.dmt_Project.getCurrentProjectInfo());
if (!cur.ok || !cur.value || cur.value.uuid !== P) {
  out.errors.push('当前工程不是计划工程：' + JSON.stringify(cur).slice(0, 300));
  return out;
}
out.project = { uuid: cur.value.uuid, friendlyName: cur.value.friendlyName, name: cur.value.name };

// 2) 等图页就绪并打开激活
out.stage = 'open_page';
let pages = [];
for (let i = 0; i < 40; i++) {
  const p = await call(() => eda.dmt_Schematic.getAllSchematicPagesInfo());
  if (p.ok && Array.isArray(p.value) && p.value.some(x => x.name === PG)) { pages = p.value; break; }
  await sleep(500);
}
const page = pages.find(x => x.name === PG);
if (!page) {
  out.errors.push('未找到原理图页 ' + PG + '（现有页：' + JSON.stringify(pages.map(x => x.name)) + '）');
  return out;
}
out.page = { uuid: page.uuid, name: page.name };
let tab = null;
for (let i = 0; i < 6 && !tab; i++) {
  const t = await call(() => eda.dmt_EditorControl.openDocument(page.uuid));
  if (t.ok && typeof t.value === 'string' && t.value) tab = t.value; else await sleep(600);
}
if (!tab) { out.errors.push('openDocument 失败'); return out; }
let docReady = false;
for (let i = 0; i < 6 && !docReady; i++) {
  const r = await call(() => eda.dmt_EditorControl.waitForDocumentReady(tab, 20000));
  docReady = !!(r.ok && r.value === true);
  if (!docReady) await sleep(600);
}
const act = await call(() => eda.dmt_EditorControl.activateDocument(tab));
out.tabId = tab;
out.pageReady = docReady;
out.pageActivated = !!(act.ok && act.value === true);
if (!docReady || !out.pageActivated) {
  out.errors.push('图页未就绪或未激活：ready=' + docReady + ' act=' + JSON.stringify(act).slice(0, 200));
  return out;
}

// 3) 空页检查：同一工程上重复写入会污染结果，必须拒绝
out.stage = 'empty_check';
for (const c of A.components) {
  const r = await call(() => eda.sch_SourcePrimitiveComponent.get({ ...ctx, designator: c.designator }));
  if (r.ok) {
    out.errors.push('页面非空：已存在位号 ' + c.designator + '，拒绝覆盖写入（仅允许在新建/隔离的空工程生成）');
    out.stage = 'not_empty';
    return out;
  }
}
const preNet = await call(() => eda.sch_Netlist.getNetlist('Protel2'));
const preText = preNet.ok ? asText(preNet.value) : '';
if (/\n\(/.test(preText.replace(/\r/g, ''))) {
  out.errors.push('页面已有网表网络块（可能残留导线），拒绝覆盖写入');
  out.stage = 'not_empty';
  return out;
}

// 4) 放置器件并回读实际引脚几何（期望坐标仅作核对，连线一律用实际回读坐标）
out.stage = 'place';
for (const c of A.components) {
  const add = await call(() => eda.sch_SourcePrimitiveComponent.add({
    ...ctx, libraryUuid: LIB, name: c.device_name, x: c.x, y: c.y,
    rotation: c.rotation, mirror: !!c.mirror, designator: c.designator, properties: c.properties || {},
  }));
  if (!add.ok || !add.value || !add.value.primitiveId) {
    return await doRollback('放置 ' + c.designator + ' 失败：' + JSON.stringify(add.error || add));
  }
  const pid = add.value.primitiveId;
  cleanup.comps.push(pid);
  if (add.value.designator && add.value.designator !== c.designator) {
    return await doRollback('位号未按计划分配：期望 ' + c.designator + '，实际 ' + add.value.designator);
  }
  const geo = await call(() => eda.sch_SourcePin.getGeometry({ ...ctx, primitiveId: pid }));
  if (!geo.ok || !Array.isArray(geo.value)) {
    return await doRollback('读取 ' + c.designator + ' 引脚几何失败：' + JSON.stringify(geo.error || geo));
  }
  const pins = {};
  for (const p of geo.value) {
    pins[String(p.pinNumber)] = { pinNumber: String(p.pinNumber), pinName: p.pinName, x: p.x, y: p.y, pinId: p.pinId };
  }
  // 核对位号、引脚号集合、引脚功能名与旋转/镜像后的实际坐标
  const expNums = Object.keys(c.expected_pins).sort();
  const actNums = Object.keys(pins).sort();
  if (JSON.stringify(expNums) !== JSON.stringify(actNums)) {
    return await doRollback(c.designator + ' 引脚号集合不符：期望 ' + expNums + ' 实际 ' + actNums);
  }
  for (const n of expNums) {
    const e = c.expected_pins[n], a = pins[n];
    if (Math.abs(a.x - e.x) > 0.011 || Math.abs(a.y - e.y) > 0.011) {
      return await doRollback(c.designator + '.' + n + ' 实际引脚坐标 (' + a.x + ',' + a.y + ') 与期望 (' + e.x + ',' + e.y + ') 不符');
    }
    if (e.name !== undefined && a.pinName !== undefined && String(a.pinName) !== String(e.name)) {
      return await doRollback(c.designator + '.' + n + ' 引脚功能名不符：实际 ' + a.pinName + ' 期望 ' + e.name);
    }
  }
  out.placed.push({ designator: c.designator, primitiveId: pid, deviceName: c.device_name, x: c.x, y: c.y, rotation: c.rotation, mirror: !!c.mirror });
  out.pinGeometry[c.designator] = pins;
}
note('place', 'placed ' + out.placed.length + ' components');

// 5) 解析折线端点（引脚取实际回读坐标），每个 WIRE 组一次 add（同组网络名只绘制一次）
out.stage = 'wires';
const pinIndex = {};
for (const des of Object.keys(out.pinGeometry)) {
  for (const n of Object.keys(out.pinGeometry[des])) {
    const p = out.pinGeometry[des][n];
    pinIndex[des + '.' + n] = p;
  }
}
function resolveEp(ep) {
  if (ep.pt) return { x: ep.pt[0], y: ep.pt[1], ref: 'pt(' + ep.pt[0] + ',' + ep.pt[1] + ')' };
  const des = ep.pin[0], num = String(ep.pin[1]);
  const p = pinIndex[des + '.' + num];
  if (!p) throw new Error('未知引脚 ' + des + '.' + num);
  return { x: p.x, y: p.y, ref: des + '.' + num };
}
out.trailsRealized = [];
for (const tr of (A.wireTrails || [])) {
  let pts;
  try { pts = (tr.points || []).map(resolveEp); }
  catch (e) { return await doRollback('折线端点解析失败：' + String(e && e.message || e)); }
  if (pts.length < 2) return await doRollback('折线点数不足：' + tr.net);
  const line = [];
  for (let i = 0; i < pts.length; i++) {
    const p = pts[i];
    line.push([p.x, p.y]);
    if (i > 0) {
      const q = pts[i - 1];
      if (p.x !== q.x && p.y !== q.y) return await doRollback('导线非轴对齐：' + tr.net + ' ' + q.ref + ' -> ' + p.ref);
      if (p.x === q.x && p.y === q.y) return await doRollback('导线零长度：' + tr.net + ' ' + p.ref);
    }
  }
  // 网络名由该导线组 net 字段表达：同一网络的多个折线组共享网络名并在端点重合处连通
  const add = await call(() => eda.sch_SourcePrimitiveWire.add({ ...ctx, line, net: tr.net }));
  if (!add.ok || !add.value || !add.value.primitiveId) {
    return await doRollback('添加导线失败 ' + tr.net + '：' + JSON.stringify(add.error || add));
  }
  const pid = add.value.primitiveId;
  cleanup.wires.push(pid);
  out.trailsRealized.push({ net: tr.net, primitiveId: pid, points: line, refs: pts.map(p => p.ref), returnedNet: add.value.net });
  for (let i = 1; i < pts.length; i++) {
    out.wiresRealized.push({
      net: tr.net, primitiveId: pid, trailIndex: out.trailsRealized.length - 1,
      a: [pts[i - 1].x, pts[i - 1].y], b: [pts[i].x, pts[i].y],
      aRef: pts[i - 1].ref, bRef: pts[i].ref,
    });
  }
}
note('wires', 'added ' + out.trailsRealized.length + ' wire trails / ' + out.wiresRealized.length + ' segments');

// 6) No-Connect（EN 悬空使能）
out.stage = 'no_connect';
for (const nc of A.noConnects || []) {
  const p = pinIndex[nc.designator + '.' + nc.pinNumber];
  if (!p) return await doRollback('NoConnect 引脚不存在：' + nc.designator + '.' + nc.pinNumber);
  const r = await call(() => eda.sch_SourcePin.setNoConnect({ ...ctx, primitiveId: out.placed.find(x => x.designator === nc.designator).primitiveId, pinId: p.pinId, noConnect: true }));
  if (!r.ok) return await doRollback('设置 NoConnect 失败 ' + nc.designator + '.' + nc.pinNumber + '：' + JSON.stringify(r.error || r));
  out.noConnects.push({ designator: nc.designator, pinNumber: nc.pinNumber, pinId: p.pinId, value: r.value });
}

// 7) 网络标签（可选可读性标注；不改变已由导线 net 表达的网络）
out.stage = 'net_labels';
for (const lb of A.netLabels || []) {
  const r = await call(() => eda.sch_SourcePrimitiveAttribute.addNetLabel({ ...ctx, net: lb.net, x: lb.x, y: lb.y, rotation: 0 }));
  if (r.ok && r.value && r.value.primitiveId) {
    cleanup.labels.push(r.value.primitiveId);
    out.netLabels.push({ net: lb.net, x: lb.x, y: lb.y, primitiveId: r.value.primitiveId });
  } else {
    out.errors.push('网络标签添加失败（非致命，继续）：' + JSON.stringify(lb) + ' -> ' + JSON.stringify(r.error || r));
  }
}

// 8) 文字说明（标题、EN 有意未连接说明）
out.stage = 'texts';
for (const t of A.texts || []) {
  const r = await call(() => eda.sch_SourcePrimitiveText.add({ ...ctx, text: t.text, x: t.x, y: t.y, rotation: 0 }));
  if (r.ok && r.value && r.value.primitiveId) {
    cleanup.texts.push(r.value.primitiveId);
    out.texts.push({ role: t.role, text: t.text, x: t.x, y: t.y, primitiveId: r.value.primitiveId });
  } else {
    return await doRollback('文字添加失败 ' + JSON.stringify(t) + '：' + JSON.stringify(r.error || r));
  }
}

// 9) 屏障：等待落盘与画布一致，然后采集「保存前」快照
out.stage = 'pre_save_capture';
const persist1 = await call(() => eda.sch_SourceDocument.waitForPersistReady({ projectId: P, timeoutMs: 30000 }));
const consist1 = await call(() => eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 }));
if (!persist1.ok || !consist1.ok || (consist1.value && consist1.value.timeout)) {
  return await doRollback('屏障失败：persist=' + JSON.stringify(persist1).slice(0, 200) + ' consistent=' + JSON.stringify(consist1).slice(0, 200));
}

async function snapshot(tag, wantPng) {
  const snap = { tag, netProtel: null, netJlc: null, drcVerbose: null, drcBool: null, bom: null, png: null, persistState: null, components: {} };
  const c2 = await call(() => eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 }));
  snap.consistent = c2.ok ? c2.value : c2;
  const np = await call(() => eda.sch_Netlist.getNetlist('Protel2'));
  snap.netProtel = np.ok ? asText(np.value) : null;
  if (!np.ok) snap.errProtel = np.error || np;
  const nj = await call(() => eda.sch_Netlist.getNetlist('JLCEDA'));
  snap.netJlc = nj.ok ? asText(nj.value) : null;
  if (!nj.ok) snap.errJlc = nj.error || nj;
  const dv = await call(() => eda.sch_Drc.check(true, false, true));
  snap.drcVerbose = dv.ok ? dv.value : null;
  if (!dv.ok) snap.errDrc = dv.error || dv;
  const db = await call(() => eda.sch_Drc.check(true, false, false));
  snap.drcBool = db.ok ? db.value : null;
  const ps = await call(() => eda.sch_SourceDocument.getPersistState({ projectId: P }));
  snap.persistState = ps.ok ? ps.value : ps;
  // BOM（CSV）
  const bf = await call(() => eda.sch_ManufactureData.getBomFile('bom_' + tag, 'csv'));
  if (bf.ok && bf.value) {
    const sv = await call(() => eda.sys_FileSystem.saveFileToFileSystem(OUT + 'bom_' + tag + '.csv', bf.value));
    snap.bom = { name: bf.value.name || ('bom_' + tag + '.csv'), size: bf.value.size, saved: !!(sv.ok && sv.value === true) };
  } else snap.bom = { error: JSON.stringify(bf).slice(0, 300) };
  if (wantPng) {
    const pf = await call(() => eda.sch_ManufactureData.getPngFile('schematic_' + tag, { width: 2400 }));
    if (pf.ok && pf.value) {
      const sv = await call(() => eda.sys_FileSystem.saveFileToFileSystem(OUT + 'schematic_' + tag + '.png', pf.value));
      snap.png = { name: pf.value.name || ('schematic_' + tag + '.png'), size: pf.value.size, saved: !!(sv.ok && sv.value === true) };
    } else snap.png = { error: JSON.stringify(pf).slice(0, 300) };
  }
  // 属性/位置回读
  for (const des of (A.readbackDesignators || A.components.map(x => x.designator))) {
    const r = await call(() => eda.sch_SourcePrimitiveComponent.get({ ...ctx, designator: des }));
    if (r.ok && r.value) {
      snap.components[des] = {
        primitiveId: r.value.primitiveId, designator: r.value.designator,
        x: r.value.x, y: r.value.y, rotation: r.value.rotation, mirror: r.value.mirror,
        subPartName: r.value.subPartName, properties: r.value.properties,
        pins: (r.value.pins || []).map(p => ({ pinNumber: p.pinNumber, pinName: p.pinName, x: p.x, y: p.y, pinId: p.pinId })),
      };
    } else snap.components[des] = { error: r.error || r };
  }
  return snap;
}

out.preSave = await snapshot('presave', true);
out.stage = 'save';
const saveRes = await call(() => eda.sch_Document.save());
out.save = { raw: saveRes.ok ? saveRes.value : null, error: saveRes.ok ? null : saveRes };
const saveOk = saveRes.ok && (saveRes.value === true || (saveRes.value && saveRes.value.ok === true && saveRes.value.value !== false));
out.save.ok = !!saveOk;
const persist2 = await call(() => eda.sch_SourceDocument.waitForPersistReady({ projectId: P, timeoutMs: 30000 }));
const consist2 = await call(() => eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 }));
out.afterSave = { persist: persist2.ok ? persist2.value : persist2, consistent: consist2.ok ? consist2.value : consist2 };
if (!saveOk) {
  out.errors.push('sch_Document.save() 返回失败：' + JSON.stringify(saveRes).slice(0, 300));
  out.stage = 'save_failed';
  return out;
}
out.stage = 'done';
out.ok = true;
return out;
