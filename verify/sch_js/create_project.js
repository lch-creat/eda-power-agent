// VoltReach V0.3 新建隔离工程（通过 EDA 原生 dmt_Project.createProject；只创建新建测试工程，不触碰既有用户工程）
const A = __ARGS__;
const sleep = (ms) => new Promise(r => eda.sys_Timer.setTimeoutTimer('v03n' + Math.random(), ms, r));
const safe = async (fn) => {
  try { return { ok: true, value: await fn() }; }
  catch (e) { return { ok: false, thrown: String((e && e.message) || e), code: e && e.code }; }
};
const out = { ok: false, errors: [] };
let uuid = null;
for (let i = 0; i < 3 && !uuid; i++) {
  const r = await safe(() => eda.dmt_Project.createProject(A.friendlyName, A.projectName, undefined, undefined, A.description));
  if (r.ok && typeof r.value === 'string' && r.value) uuid = r.value;
  else { out.errors.push('createProject 失败：' + JSON.stringify(r).slice(0, 300)); await sleep(1000); }
}
if (!uuid) return out;
out.uuid = uuid;
await sleep(2000);
const info = await safe(() => eda.dmt_Project.getProjectInfo(uuid));
out.info = info.ok ? { friendlyName: info.value && info.value.friendlyName, name: info.value && info.value.name, description: info.value && info.value.description } : info;
out.ok = true;
return out;
