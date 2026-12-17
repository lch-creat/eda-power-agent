// VoltReach V0.3 工程状态探针（只读）
const sleep = (ms) => new Promise(r => eda.sys_Timer.setTimeoutTimer('v03p' + Math.random(), ms, r));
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
const out = { ok: false, errors: [] };
let cur = null;
for (let i = 0; i < 30 && !cur; i++) {
  const c = await call(() => eda.dmt_Project.getCurrentProjectInfo());
  if (c.ok && c.value && c.value.uuid) cur = c.value; else await sleep(500);
}
if (!cur) { out.errors.push('getCurrentProjectInfo 不可用'); return out; }
out.project = { uuid: cur.uuid, friendlyName: cur.friendlyName, name: cur.name, description: cur.description };
let pages = null;
for (let i = 0; i < 20; i++) {
  const p = await call(() => eda.dmt_Schematic.getAllSchematicPagesInfo());
  if (p.ok && Array.isArray(p.value) && p.value.length) { pages = p.value.map(x => ({ name: x.name, uuid: x.uuid })); break; }
  await sleep(500);
}
out.pages = pages;
const v = await call(() => eda.sys_Environment.getEditorCurrentVersion());
out.editorVersion = v.ok ? v.value : null;
const half = await call(() => eda.sys_Environment.isHalfOfflineMode());
out.isHalfOfflineMode = half.ok ? half.value : null;
out.ok = !!(out.project && pages);
return out;
