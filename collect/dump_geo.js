const norm = x => (x && x.value) || x || [];

const pls = norm(await eda.pcb_PrimitivePolyline.getAll());
const outline = pls.filter(p => p.layer === 11).map(p => p.polygon);

const pads = norm(await eda.pcb_PrimitivePad.getAll()).map(p => ({
  n: p.padNumber, x: p.x, y: p.y, net: p.net, layer: p.layer,
  shape: p.pad, hole: p.hole,
}));

const tracks = norm(await eda.pcb_PrimitiveLine.getAll()).map(l => ({
  net: l.net, layer: l.layer, x1: l.startX, y1: l.startY, x2: l.endX, y2: l.endY, w: l.lineWidth,
}));

const vias = norm(await eda.pcb_PrimitiveVia.getAll()).map(v => ({
  x: v.x, y: v.y, od: v.diameter, id: v.holeSize, net: v.net,
}));

const strs = norm(await eda.pcb_PrimitiveString.getAll()).map(s => ({
  t: s.text, x: s.x, y: s.y, fs: s.fontSize, layer: s.layer,
}));

const comps = norm(await eda.pcb_PrimitiveComponent.getAll()).map(c => ({
  d: c.designator, x: c.x, y: c.y, rot: c.rotation,
}));

return {
  board: { w: 1968.5, h: 1181.1 },
  outline, nPads: pads.length, pads, nTracks: tracks.length, tracks,
  nVias: vias.length, vias, strs, comps,
};
