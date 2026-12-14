// 在 EDA 会话内读取当前工程的 PCB 真实几何，返回 geo.json 同构对象。
// 用法：lceda-pro invoke --session <id> --code-file collect/dump_geo_live.js > geo.raw.json
// 与旧 dump_geo.js 的区别：板框尺寸由几何算出（不再硬编码）、含铺铜、先等工程与文档就绪。
const norm = x => (x && x.value) || x || [];
const wait = ms => new Promise(r => setTimeout(r, ms));

// EDA 的多边形是 "路径"：数字与命令字混在一个数组里，例如
//   [0,0,"L",0,1181.1,1968.5,1181.1,1968.5,0,0,0]
// 不能按「每两个数一个点」硬切，必须按命令字游标走。
function asPath(v) {
  // 板框的 polyline.polygon 和铺铜的 complexPolygon 都是 {polygon:[...]} 包一层，
  // 少数情况下直接给数组。统一剥到数组。
  let cur = v, guard = 0;
  while (cur && !Array.isArray(cur) && cur.polygon && guard++ < 5) cur = cur.polygon;
  return Array.isArray(cur) ? cur : [];
}

function pathPoints(path) {
  path = asPath(path);
  if (!path.length) return [];
  const pts = [];
  let i = 0, cur = null;
  while (i < path.length) {
    const v = path[i];
    if (typeof v === 'string') { cur = v; i++; continue; }
    if (typeof v !== 'number') { i++; continue; }
    if (cur === 'R' || cur === 'C' || cur === 'ARC') { i++; continue; }
    if (i + 1 < path.length && typeof path[i + 1] === 'number') {
      pts.push([v, path[i + 1]]);
      i += 2;
    } else { i++; }
  }
  return pts;
}

if (typeof eda === 'undefined') throw new Error('eda 未注入：session 不对，或没有打开编辑器');

// 1. 等工程就绪
let state = null;
for (let i = 0; i < 40; i++) {
  try { state = await eda.dmt_Project.getReadyState(); } catch (e) { state = 'ERR'; }
  if (state === 'ready') break;
  await wait(250);
}
if (state !== 'ready') throw new Error('工程未就绪，state=' + state);

// 2. 找 PCB 并打开
const pav = await eda.dmt_Pcb.getAllPcbsInfo();
let pcbs = norm(pav);
if (!pcbs.length) {
  const proj = await eda.dmt_Project.getCurrentProjectInfo();
  const boards = (proj && proj.data) || [];
  const hit = boards.find(b => b && b.pcb);
  if (hit) pcbs = [{ uuid: hit.pcb.uuid, name: hit.pcb.name || hit.name }];
}
if (!pcbs.length) throw new Error('工程内没有 PCB');
const pcbUuid = pcbs[0].uuid || pcbs[0].pcbUuid;
const tabId = await eda.dmt_EditorControl.openDocument(pcbUuid);
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId);
if (!ready) throw new Error('PCB 文档未就绪');

// 3. 取数
const outline = norm(await eda.pcb_PrimitivePolyline.getAll())
  .filter(p => p.layer === 11)
  .map(p => ({ polygon: [].concat(...pathPoints(p.polygon)) }))
  .filter(o => o.polygon.length >= 6);

const pads = norm(await eda.pcb_PrimitivePad.getAll()).map(p => ({
  n: p.padNumber, x: p.x, y: p.y, net: p.net, layer: p.layer,
  shape: p.pad, hole: p.hole,
}));

const tracks = norm(await eda.pcb_PrimitiveLine.getAll()).map(l => ({
  net: l.net, layer: l.layer, x1: l.startX, y1: l.startY,
  x2: l.endX, y2: l.endY, w: l.lineWidth,
}));

const vias = norm(await eda.pcb_PrimitiveVia.getAll()).map(v => ({
  x: v.x, y: v.y, od: v.diameter, hole: v.holeSize, net: v.net,
}));

const comps = norm(await eda.pcb_PrimitiveComponent.getAll()).map(c => ({
  d: c.designator, x: c.x, y: c.y, rot: c.rotation,
}));

const poursRaw = norm(await eda.pcb_PrimitivePour.getAll());
const pours = poursRaw.map(q => {
  const cp = q.complexPolygon || {};
  return {
    net: q.net || q.netName || '',
    layer: q.layer,
    pts: pathPoints(cp.polygon || q.polygon || q.points || []),
  };
}).filter(q => q.net && q.pts.length >= 3);

// 4. 板框尺寸由几何算出
let xs = [], ys = [];
for (const poly of outline) {
  for (let i = 0; i + 1 < poly.polygon.length; i += 2) {
    xs.push(poly.polygon[i]); ys.push(poly.polygon[i + 1]);
  }
}
if (!xs.length) {
  for (const p of pads) { xs.push(p.x); ys.push(p.y); }
}
const board = xs.length
  ? { w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys) }
  : { w: 0, h: 0 };

return {
  _source: 'lceda-pro invoke (live)',
  _pcb: pcbs[0].name || pcbUuid,
  _pourKeys: poursRaw.length ? Object.keys(poursRaw[0]) : [],
  board, outline,
  nPads: pads.length, pads,
  nTracks: tracks.length, tracks,
  nVias: vias.length, vias,
  nPours: pours.length, pours,
  strs: [], comps,
};
