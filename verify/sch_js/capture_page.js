// VoltReach V0.3 页面采集脚本（重开后回读用；同样可采集保存前快照）
// 结构化回读：网表(Protel2/JLCEDA)、ERC 原始条目、BOM、组件属性/位置/引脚；截图仅作展示与人工复核。

const A = __ARGS__;
const P = A.projectId, S = A.schematicName, PG = A.pageName;
const ctx = { projectId: P, schematicName: S, pageName: PG };
const OUT = A.stageDir;
const sleep = (ms) => new Promise(r => eda.sys_Timer.setTimeoutTimer('v03c' + Math.random(), ms, r));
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

const out = { ok: false, stage: 'start', project: null, page: null, errors: [] };

// 1) 工程身份
out.stage = 'project_check';
for (let i = 0; i < 30; i++) {
  const c = await call(() => eda.dmt_Project.getCurrentProjectInfo());
  if (c.ok && c.value && c.value.uuid === P) { out.project = { uuid: c.value.uuid, friendlyName: c.value.friendlyName, name: c.value.name }; break; }
  await sleep(500);
}
if (!out.project) { out.errors.push('当前工程不是计划工程 ' + P); return out; }

out.stage = 'open_page';
let pages = [];
for (let i = 0; i < 40; i++) {
  const p = await call(() => eda.dmt_Schematic.getAllSchematicPagesInfo());
  if (p.ok && Array.isArray(p.value) && p.value.some(x => x.name === PG)) { pages = p.value; break; }
  await sleep(500);
}
const page = pages.find(x => x.name === PG);
if (!page) { out.errors.push('未找到图页 ' + PG); return out; }
out.page = { uuid: page.uuid, name: page.name };
let tab = null;
for (let i = 0; i < 6 && !tab; i++) {
  const t = await call(() => eda.dmt_EditorControl.openDocument(page.uuid));
  if (t.ok && typeof t.value === 'string' && t.value) tab = t.value; else await sleep(600);
}
if (!tab) { out.errors.push('openDocument 失败'); return out; }
let ready = false;
for (let i = 0; i < 6 && !ready; i++) {
  const r = await call(() => eda.dmt_EditorControl.waitForDocumentReady(tab, 20000));
  ready = !!(r.ok && r.value === true);
  if (!ready) await sleep(600);
}
const act = await call(() => eda.dmt_EditorControl.activateDocument(tab));
out.tabId = tab;
out.pageReady = ready;
out.pageActivated = !!(act.ok && act.value === true);
if (!ready || !out.pageActivated) { out.errors.push('图页未就绪/未激活'); return out; }

out.stage = 'wait_consistent';
const consist = await call(() => eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 }));
out.consistent = consist.ok ? consist.value : consist;
if (!consist.ok || (consist.value && consist.value.timeout)) { out.errors.push('waitForAllDocsConsistent 失败/超时：' + JSON.stringify(consist).slice(0, 200)); return out; }
const persist = await call(() => eda.sch_SourceDocument.waitForPersistReady({ projectId: P, timeoutMs: 30000 }));
out.persistReady = persist.ok ? persist.value : persist;

out.stage = 'capture';
const tag = A.tag || 'reopen';
const np = await call(() => eda.sch_Netlist.getNetlist('Protel2'));
out.netProtel = np.ok ? asText(np.value) : null;
if (!np.ok) out.errors.push('Protel2 网表读取失败：' + JSON.stringify(np.error || np).slice(0, 200));
const nj = await call(() => eda.sch_Netlist.getNetlist('JLCEDA'));
out.netJlc = nj.ok ? asText(nj.value) : null;
if (!nj.ok) out.errors.push('JLCEDA 网表读取失败：' + JSON.stringify(nj.error || nj).slice(0, 200));
const dv = await call(() => eda.sch_Drc.check(true, false, true));
out.drcVerbose = dv.ok ? dv.value : null;
out.drcVerboseOk = !!dv.ok;
if (!dv.ok) out.errors.push('ERC(verbose) 失败：' + JSON.stringify(dv.error || dv).slice(0, 200));
const db = await call(() => eda.sch_Drc.check(true, false, false));
out.drcBool = db.ok ? db.value : null;
if (!db.ok) out.errors.push('ERC(bool) 失败：' + JSON.stringify(db.error || db).slice(0, 200));
const ps = await call(() => eda.sch_SourceDocument.getPersistState({ projectId: P }));
out.persistState = ps.ok ? ps.value : ps;

// BOM CSV
const bf = await call(() => eda.sch_ManufactureData.getBomFile('bom_' + tag, 'csv'));
if (bf.ok && bf.value) {
  const sv = await call(() => eda.sys_FileSystem.saveFileToFileSystem(OUT + 'bom_' + tag + '.csv', bf.value));
  out.bom = { name: bf.value.name || ('bom_' + tag + '.csv'), size: bf.value.size, saved: !!(sv.ok && sv.value === true) };
  if (!(sv.ok && sv.value === true)) out.errors.push('BOM 落盘失败：' + JSON.stringify(sv).slice(0, 200));
} else { out.bom = { error: JSON.stringify(bf).slice(0, 300) }; out.errors.push('BOM 导出失败'); }

// PNG（仅展示与人工美观复核）
if (A.wantPng !== false) {
  const pf = await call(() => eda.sch_ManufactureData.getPngFile('schematic_' + tag, { width: 2400 }));
  if (pf.ok && pf.value) {
    const sv = await call(() => eda.sys_FileSystem.saveFileToFileSystem(OUT + 'schematic_' + tag + '.png', pf.value));
    out.png = { name: pf.value.name || ('schematic_' + tag + '.png'), size: pf.value.size, saved: !!(sv.ok && sv.value === true) };
    if (!(sv.ok && sv.value === true)) out.errors.push('PNG 落盘失败：' + JSON.stringify(sv).slice(0, 200));
  } else { out.png = { error: JSON.stringify(pf).slice(0, 300) }; out.errors.push('PNG 导出失败'); }
}

// 组件属性 / 位置 / 引脚回读
out.components = {};
for (const des of (A.designators || [])) {
  const r = await call(() => eda.sch_SourcePrimitiveComponent.get({ ...ctx, designator: des }));
  if (r.ok && r.value) {
    out.components[des] = {
      primitiveId: r.value.primitiveId, designator: r.value.designator,
      x: r.value.x, y: r.value.y, rotation: r.value.rotation, mirror: r.value.mirror,
      subPartName: r.value.subPartName, properties: r.value.properties,
      pins: (r.value.pins || []).map(p => ({ pinNumber: p.pinNumber, pinName: p.pinName, x: p.x, y: p.y, pinId: p.pinId })),
    };
  } else out.components[des] = { error: r.error || r };
}

const ver = await call(() => eda.sys_Environment.getEditorCurrentVersion());
out.editorVersion = ver.ok ? ver.value : null;
out.stage = 'done';
out.ok = out.errors.length === 0;
return out;
