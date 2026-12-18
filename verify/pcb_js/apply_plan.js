// VoltReach V0.4/V0.4.1：在隔离工程的 PCB 内应用布局、板框、显式铜段与通孔（仅当前会话，不触碰工程外文件）
// 入参由调用方注入 const __ARGS__ = {...}：
//   projectUuid(必填), pcbUuid(必填), placements{des:{x,y,rotation}}, outline[[x,y]...], outlineWidth,
//   tracks[{id,net,layer,width,x1,y1,x2,y2}], vias[{id,net,x,y,hole,diameter}], save(bool)
// V0.4.1 保护：
//   * 目标 PCB 必须由 pcbUuid 精确指定且工程内唯一，绝不回退首板；
//   * --reset 已停用，任何情况下不删除既有走线/过孔/板框；
//   * 写入前只读检查：已有走线/过孔/层 11 板框或缺少器件 -> 直接拒绝，零修改。
const A = __ARGS__ || {};
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const norm = x => (x && x.value) || x || [];
const safe = async (fn) => { try { return { ok: true, value: await fn() }; } catch (e) { return { ok: false, err: String((e && e.message) || e), code: e && e.code }; } };

function refuse(errors, extra) {
  return Object.assign({ ok: false, projectUuid: A.projectUuid || null, pcbUuid: A.pcbUuid || null,
    reset: {}, placed: [], tracksCreated: [], viasCreated: [], outlineCreated: [], saved: false, errors: errors }, extra || {});
}

if (A.reset) return refuse(['--reset 已停用：拒绝破坏性重置/删除既有板框与铜对象']);
if (!A.projectUuid) return refuse(['缺少目标 projectUuid，拒绝写入']);
if (!A.pcbUuid) return refuse(['缺少目标 pcbUuid，拒绝写入（禁止回退首板）']);

let state = null;
for (let i = 0; i < 80; i++) {
  try { state = await eda.dmt_Project.getReadyState(); } catch (e) { state = 'ERR:' + e; }
  if (state === 'ready') break;
  await sleep(250);
}
if (state !== 'ready') throw new Error('工程未就绪: ' + state);
const proj = await eda.dmt_Project.getCurrentProjectInfo();
const projectUuid = proj && (proj.uuid || proj.projectUuid);
if (!projectUuid) throw new Error('无法读取工程 UUID');
if (projectUuid !== A.projectUuid) return refuse(['工程 UUID 不符，拒绝写入：' + projectUuid + ' vs ' + A.projectUuid]);

const pcbs = norm(await eda.dmt_Pcb.getAllPcbsInfo());
if (!pcbs.length) return refuse(['工程内没有 PCB']);
if (pcbs.length !== 1) return refuse(['工程内 PCB 不唯一（' + pcbs.length + ' 块），拒绝写入']);
const pcb = pcbs.find(p => p.uuid === A.pcbUuid);
if (!pcb) return refuse(['目标 PCB 不存在（uuid=' + A.pcbUuid + '），拒绝回退首板']);
const tabId = await eda.dmt_EditorControl.openDocument(pcb.uuid);
if (!tabId || !(await eda.dmt_EditorControl.waitForDocumentReady(tabId))) return refuse(['PCB 文档未就绪']);

// 写入前只读检查：已有走线/过孔/板框/器件不符 -> 零修改拒绝
const preLines = norm(await eda.pcb_PrimitiveLine.getAll());
const preVias = norm(await eda.pcb_PrimitiveVia.getAll());
const prePolys = norm(await eda.pcb_PrimitivePolyline.getAll());
const oldOutline = prePolys.filter(p => p.getState_Layer() === 11);
if (preLines.length) return refuse(['目标 PCB 已有 ' + preLines.length + ' 段走线/线段，拒绝覆盖', ], { guard: 'existing_lines', count: preLines.length });
if (preVias.length) return refuse(['目标 PCB 已有 ' + preVias.length + ' 个过孔，拒绝覆盖'], { guard: 'existing_vias', count: preVias.length });
if (oldOutline.length || prePolys.length) return refuse(['目标 PCB 已有 ' + (oldOutline.length || prePolys.length) + ' 个板框/折线（层 11 共 ' + oldOutline.length + ' 个），拒绝删除或覆盖'], { guard: 'existing_outline', count: oldOutline.length, polylines: prePolys.length });

const comps = norm(await eda.pcb_PrimitiveComponent.getAll());
const byDes = {};
for (const c of comps) byDes[c.getState_Designator()] = c;
const placements = A.placements || {};
const need = Object.keys(placements).sort();
const missing = need.filter(des => !byDes[des]);
if (missing.length) return refuse(['缺少器件 ' + missing.join(',') + '，拒绝布局写入'], { guard: 'missing_components', missing: missing });
if (comps.length !== need.length) return refuse(['PCB 器件数 ' + comps.length + ' 与计划 ' + need.length + ' 不符，拒绝布局写入'], { guard: 'component_count', actual: comps.length, expected: need.length });

const out = { ok: true, projectUuid, pcbUuid: pcb.uuid, pcbName: pcb.name, reset: {}, placed: [], tracksCreated: [], viasCreated: [], outlineCreated: [], errors: [], guards: { pre_lines: 0, pre_vias: 0, pre_outline: 0 } };

// 1) 器件布局
for (const des of need) {
  const c = byDes[des];
  const p = placements[des];
  await eda.pcb_PrimitiveComponent.modify(c.getState_PrimitiveId(), { x: p.x, y: p.y, rotation: p.rotation });
  out.placed.push(des);
}
await sleep(200);

// 2) 板框（层 11，必须用 Polyline；不删除既有对象）
if (A.outline && A.outline.length >= 3) {
  const polyArr = [];
  for (let i = 0; i < A.outline.length; i++) {
    const pt = A.outline[i];
    if (i > 0) polyArr.push('L');
    polyArr.push(pt[0], pt[1]);
  }
  polyArr.push('L', A.outline[0][0], A.outline[0][1]);
  const poly = eda.pcb_MathPolygon.createPolygon(polyArr);
  const r = await safe(() => eda.pcb_PrimitivePolyline.create('', 11, poly, A.outlineWidth || 10, false));
  if (!r.ok) { out.errors.push('板框创建失败: ' + r.err); out.ok = false; }
  else out.outlineCreated.push(r.value && r.value.primitiveId ? r.value.primitiveId : 'ok');
}

// 3) 显式铜段
for (const t of (A.tracks || [])) {
  const r = await safe(() => eda.pcb_PrimitiveLine.create(t.net, t.layer, t.x1, t.y1, t.x2, t.y2, t.width, false));
  if (!r.ok) { out.errors.push('铜段创建失败 ' + t.id + ': ' + r.err); out.ok = false; break; }
  const v = r.value || {};
  const pid = v.primitiveId || (v.getState_PrimitiveId ? v.getState_PrimitiveId() : null);
  out.tracksCreated.push({ id: t.id, primitiveId: pid, net: t.net, layer: t.layer });
}

// 4) 通孔
if (out.ok) for (const v of (A.vias || [])) {
  const r = await safe(() => eda.pcb_PrimitiveVia.create(v.net, v.x, v.y, v.hole, v.diameter));
  if (!r.ok) { out.errors.push('过孔创建失败 ' + v.id + ': ' + r.err); out.ok = false; break; }
  const val = r.value || {};
  const pid = val.primitiveId || (val.getState_PrimitiveId ? val.getState_PrimitiveId() : null);
  out.viasCreated.push({ id: v.id, primitiveId: pid, net: v.net, x: v.x, y: v.y });
}

if (out.ok && A.save !== false) {
  await sleep(800);
  const sr = await safe(() => eda.pcb_Document.save());
  out.saved = sr.ok ? !!sr.value : false;
  out.saveErr = sr.ok ? null : sr.err;
} else {
  out.saved = false;
}
out.state = state;
return out;
