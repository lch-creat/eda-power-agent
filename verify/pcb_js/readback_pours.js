// VoltReach V0.8.1：在指定隔离 PCB 上只读采集铺铜/填充/区域/板框列表（不写任何对象）。
// 目的：区分“确认没有铺铜（接口可读且逐项为空）”与“接口未采到/异常/非空”。
// 任何列表返回非数组、调用抛错、模型对象无法读取，均判 readable=false；未确认前不得视为空。
const A = __ARGS__ || {};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const strictList = (r) => Array.isArray(r) ? r : ((r && typeof r === 'object' && Array.isArray(r.value)) ? r.value : null);
const errText = (e) => String((e && e.message) || e);

const out = {
  schema: 'voltreach.v081.pours_readback.v1', ok: false, executed: false,
  projectUuid: null, pcbUuid: null, errors: [],
  copper: null, copper_empty: false, outline_readable: false, outline_ids: [], outline_count: 0,
  all_readable: false, note: '只读 getAll；不修改 PCB；未确认/异常一律不得视为“无铺铜”',
};

let state = null;
for (let i = 0; i < 80; i++) {
  try { state = await eda.dmt_Project.getReadyState(); } catch (e) { state = 'ERR:' + errText(e); }
  if (state === 'ready') break;
  await sleep(250);
}
if (state !== 'ready') { out.errors.push('工程未就绪：' + state); return out; }
let proj = null;
try { proj = await eda.dmt_Project.getCurrentProjectInfo(); } catch (e) { out.errors.push('读取工程信息失败：' + errText(e)); return out; }
const pu = proj && (proj.uuid || proj.projectUuid);
out.projectUuid = pu || null;
if (!pu) { out.errors.push('未取得工程 UUID'); return out; }
if (A.projectUuid !== undefined && pu !== A.projectUuid) { out.errors.push('工程 UUID 不符：' + pu + ' vs ' + A.projectUuid); return out; }
let pcbs = null;
try { pcbs = strictList(await eda.dmt_Pcb.getAllPcbsInfo()); } catch (e) { pcbs = null; }
if (pcbs === null) { out.errors.push('PCB 列表读取失败或非数组'); return out; }
if (pcbs.length !== 1) { out.errors.push('工程内 PCB 不唯一（' + pcbs.length + ' 块）'); return out; }
const pcb = pcbs[0];
const pcbUuid = pcb && pcb.uuid;
out.pcbUuid = pcbUuid || null;
if (!pcbUuid) { out.errors.push('PCB 缺少 UUID'); return out; }
if (A.pcbUuid !== undefined && pcbUuid !== A.pcbUuid) { out.errors.push('PCB UUID 不符：' + pcbUuid + ' vs ' + A.pcbUuid); return out; }
let tab = null;
try { tab = await eda.dmt_EditorControl.openDocument(pcbUuid); } catch (e) { out.errors.push('打开 PCB 文档失败：' + errText(e)); return out; }
let ready = false;
try { ready = !!(tab && await eda.dmt_EditorControl.waitForDocumentReady(tab)); } catch (e) { out.errors.push('等待 PCB 就绪异常：' + errText(e)); }
if (!ready) { out.errors.push('PCB 文档未就绪'); return out; }
await sleep(250);
out.executed = true;

async function readList(label, getter) {
  let raw;
  try { raw = await getter(); } catch (e) { return { label, readable: false, count: null, ids: [], error: '调用异常：' + errText(e) }; }
  const arr = strictList(raw);
  if (arr === null) { return { label, readable: false, count: null, ids: [], error: '返回非数组（' + (raw === null ? 'null' : typeof raw) + '）' }; }
  const ids = [];
  for (let i = 0; i < arr.length && i < 200; i++) {
    const it = arr[i];
    let id = null;
    try {
      if (it && typeof it.getState_PrimitiveId === 'function') id = it.getState_PrimitiveId();
      else if (it && typeof it.primitiveId === 'string') id = it.primitiveId;
    } catch (e) { id = null; }
    ids.push(id === undefined ? null : id);
  }
  return { label, readable: true, count: arr.length, ids, error: null };
}

const copper = {
  pour: await readList('PCB_PrimitivePour(覆铜边框)', () => eda.pcb_PrimitivePour.getAll()),
  poured: await readList('PCB_PrimitivePoured(覆铜填充)', () => eda.pcb_PrimitivePoured.getAll()),
  fill: await readList('PCB_PrimitiveFill(填充)', () => eda.pcb_PrimitiveFill.getAll()),
  region: await readList('PCB_PrimitiveRegion(禁止/约束区域)', () => eda.pcb_PrimitiveRegion.getAll()),
};
// 板框：读取 polyline 列表并按层 11 统计（需可读且至少 1 个）
let outline = { label: 'PCB_PrimitivePolyline(layer 11 板框)', readable: false, count: 0, ids: [], outline_count: 0, error: null };
try {
  const raw = await eda.pcb_PrimitivePolyline.getAll();
  const arr = strictList(raw);
  if (arr === null) { outline.error = '返回非数组'; } else {
    const ids = [];
    for (const p of arr) {
      let layer = null, id = null;
      try { layer = p.getState_Layer ? p.getState_Layer() : null; } catch (e) { layer = null; }
      if (layer === 11) {
        try { id = p.getState_PrimitiveId ? p.getState_PrimitiveId() : null; } catch (e) { id = null; }
        ids.push(id);
      }
    }
    outline = { label: outline.label, readable: true, count: arr.length, ids, outline_count: ids.length, error: null };
  }
} catch (e) { outline.error = '调用异常：' + errText(e); }
out.copper = { pour: copper.pour, poured: copper.poured, fill: copper.fill, region: copper.region, outline };
out.outline_readable = !!outline.readable;
out.outline_ids = outline.ids.filter((x) => typeof x === 'string').sort();
out.outline_count = outline.outline_count;
const copperKeys = ['pour', 'poured', 'fill', 'region'];
const allReadable = copperKeys.every((k) => copper[k].readable);
out.all_readable = allReadable && outline.readable;
out.copper_empty = !!(allReadable && copper.pour.count === 0 && copper.poured.count === 0 &&
                      copper.fill.count === 0 && copper.region.count === 0);
if (!out.all_readable) {
  out.errors.push('铺铜/填充/区域/板框列表未能全部可读；不得视为无铺铜');
}
if (out.all_readable && !out.copper_empty) {
  out.errors.push('检测到铺铜/填充/区域对象：' + copperKeys.filter((k) => copper[k].count > 0).map((k) => k + '=' + copper[k].count).join(','));
}
if (!out.outline_readable) out.errors.push('板框列表不可读');
if (out.outline_readable && out.outline_count < 1) out.errors.push('未找到层 11 板框');
out.ok = out.executed && out.errors.length === 0 && out.copper_empty && out.outline_readable && out.outline_count >= 1;
return out;
