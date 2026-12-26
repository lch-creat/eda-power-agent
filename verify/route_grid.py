"""Offline path witnesses, in mil. Not current streamlines or a DRC."""
from collections import defaultdict
from math import hypot, ceil, floor, isfinite


def requests(d):
    for s in d['review']['stages']:
        for x in s.get('distances', []):
            yield x['net'], x['a'], x['b']
    spec = d.get('spec') or {}
    for r in spec.get('rails', []):
        yield r['net'], r['positive'], r['out']
        for lug in spec.get('lugs', []):
            yield d['ground'], r['reference'], lug


def review_routes(d):
    partial = not d.get('regions')
    if partial:
        d = dict(d, regions=[])
    if not d.get('review', {}).get('stages') and not d.get('spec'):
        return dict(paths=[], reason='没有已识别的成对端点。')
    try:
        import numpy
        import scipy
    except ImportError:
        return dict(paths=[], reason='路径分析需要 NumPy 和 SciPy。')
    groups = defaultdict(list)
    tracks = {line.get('net') for line in d.get('lines', [])}
    for net, a, b in requests(d):
        if partial and net not in tracks:
            continue
        if (a, b) not in groups[net]:
            groups[net].append((a, b))
    out = []
    for net, pairs in groups.items():
        if not net or len(pairs) > 100 or len(out) >= 240:
            return dict(paths=out, reason='网络或端点规模超限，部分未计算。')
        try:
            primary = solve(d, net, pairs, 4)
            check = solve(d, net, pairs, 5)
        except (ValueError, IndexError, KeyError, TypeError, ArithmeticError):
            primary = check = [None] * len(pairs)
        for (a, b), x, y in zip(pairs, primary, check):
            row = dict(a=a, b=b, net=net)
            if not x or not y:
                row['reason'] = '网格证据不足或端点未接入，不能判断断路。'
            else:
                row.update(x, check_mm=y['mm'], via_agree=x['vias'] == y['vias'])
            out.append(row)
    return dict(paths=out, reason='缺少铜面数据，仅追踪有显式走线的网络。路径可能不完整。' if partial else '')


def solve(d, net, pairs, pitch):
    import numpy as np
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra
    from return_dc import raster
    pads = [p for p in d['pads'] if p['net'] == net]
    lines = [p for p in d['lines'] if p['net'] == net]
    xy = [(p['x'], p['y']) for p in pads]
    xy += [(p['x1'], p['y1']) for p in lines]+[(p['x2'], p['y2']) for p in lines]
    xy += [v for r in d['regions'] if r['net'] == net for ring in r['rings'] for v in ring]
    if not xy or len({p['id'] for p in pads}) != len(pads):
        raise ValueError('missing or duplicate')
    xx, yy = zip(*xy)
    left = floor(min(xx)/pitch)*pitch-128
    bottom = floor(min(yy)/pitch)*pitch-128
    w, h = ceil((max(xx)+128-left)/pitch)+1, ceil((max(yy)+128-bottom)/pitch)+1
    if w*h > 600000:
        raise ValueError('extent')
    x = left+pitch*np.arange(w)
    y = bottom+pitch*np.arange(h)
    masks = np.stack([raster(d, net, l, x, y) for l in (1, 2)])
    X, Y = x[None, :], y[:, None]
    if len(lines)*w*h > 100000000 or len(pads)*w*h > 100000000:
        raise ValueError('raster limit')
    for l in lines:
        if l['layer'] not in (1, 2) or not l['width'] > 0:
            raise ValueError('track')
        a, b = X-l['x1'], Y-l['y1']
        u, v = l['x2']-l['x1'], l['y2']-l['y1']
        t = np.clip((a*u+b*v)/(u*u+v*v or 1), 0, 1)
        masks[l['layer']-1] |= (a-t*u)**2+(b-t*v)**2 <= (l['width']/2)**2
    terminals = {}
    for p in pads:
        if p.get('hole') or p['layer'] not in (1, 2) or p['rotation'] % 90:
            continue
        kind, a, b, *extra = p['pad']
        if min(a, b) <= 0 or any(extra):
            continue
        if p['rotation'] % 180:
            a, b = b, a
        dx, dy = abs(X-p['x']), abs(Y-p['y'])
        if kind == 'RECT':
            shape = (dx <= a/2) & (dy <= b/2)
        elif kind == 'OVAL':
            r = min(a, b)/2
            shape = np.maximum(dx-a/2+r, 0)**2+np.maximum(dy-b/2+r, 0)**2 <= r*r
        else:
            continue
        z = p['layer']-1
        masks[z] |= shape
        i, j = int(dy.argmin()), int(dx.argmin())
        if shape[i, j]:
            terminals[p['id']] = [(z, i, j)]
    links = {}
    for p in d['vias']+d['pads']:
        hole = p.get('hole')
        if not hole:
            continue
        diameter = hole if not isinstance(hole, list) else hole[1] if hole[0] == 'ROUND' else max(hole[1:])
        if not isfinite(diameter) or diameter <= 0:
            raise ValueError('hole')
        dist = (X-p['x'])**2+(Y-p['y'])**2
        if p['net'] == net and p.get('viaType') in (0, 'NORMAL') and p.get('diameter', 0) > diameter:
            masks |= dist <= (p['diameter']/2)**2
            for i, j in zip(*np.where((dist <= (p['diameter']/2)**2) & (dist > (diameter/2)**2))):
                links[int(i), int(j)] = p['id']
        masks[:, dist <= (diameter/2)**2] = False
    for p in pads:
        hole = p.get('hole')
        if p['layer'] == 12 and p.get('metallization') and isinstance(hole, list) and hole[0] == 'ROUND':
            # Existing copper only, near the hole wall. Do not infer land diameter.
            dist = (X-p['x'])**2+(Y-p['y'])**2
            terminals[p['id']] = list(zip(*np.where(masks & (dist <= (hole[1]/2+pitch)**2))))
    ids = np.full(masks.shape, -1, dtype=np.int32)
    ids[masks] = np.arange(masks.sum())
    coords = np.argwhere(masks)
    src, dst, weights = [], [], []
    def connect(a, b, cost, ok=True):
        good = (a >= 0) & (b >= 0) & ok
        src.append(a[good])
        dst.append(b[good])
        weights.append(np.full(good.sum(), cost))
    connect(ids[:, 1:], ids[:, :-1], pitch)
    connect(ids[:, :, 1:], ids[:, :, :-1], pitch)
    q, r, s, t = ids[:, :-1, :-1], ids[:, :-1, 1:], ids[:, 1:, :-1], ids[:, 1:, 1:]
    connect(q, t, pitch*2**.5, (r >= 0) & (s >= 0))
    connect(r, s, pitch*2**.5, (q >= 0) & (t >= 0))
    if links:
        i, j = zip(*links)
        connect(ids[0, i, j], ids[1, i, j], pitch)
    graph = csr_matrix((np.concatenate(weights), (np.concatenate(src), np.concatenate(dst))),
                       shape=(len(coords), len(coords)))
    out, last = [], None
    for a, b in pairs:
        out.append(None)
        start = [ids[u] for u in terminals.get(a, []) if ids[u] >= 0]
        end = [ids[u] for u in terminals.get(b, []) if ids[u] >= 0]
        if len(start) != 1 or not end:
            continue
        if last != start[0]:
            last = start[0]
            cost, prev = dijkstra(graph, directed=False, indices=last, return_predecessors=True)
        j = min(end, key=lambda v: cost[v])
        if not isfinite(cost[j]) or not cost[j]:
            continue
        path = []
        while j != -9999:
            path.append(tuple(map(int, coords[j])))
            j = prev[j]
        out[-1] = describe(path[::-1], masks, x, y, links, pitch)
    return out


def describe(path, masks, x, y, links, pitch):
    pts, vias, lengths, spans = [], [], [], []
    def pos(z, i, j):
        return [int(x[j]), int(y[i]), z+1]
    for k, (z, i, j) in enumerate(path):
        pts.append(pos(z, i, j))
        if k:
            u, a, b = path[k-1]
            if u != z:
                vias.append(links[i, j])
            lengths.append(hypot(i-a, j-b)*pitch)
        if k < 3 or k+3 >= len(path) or path[k-3][0] != z or path[k+3][0] != z:
            continue
        # Local normal section across contiguous mask cells, not manufactured trace width.
        di, dj = i-path[k-1][1], j-path[k-1][2]
        if not (di or dj):
            continue
        ends = []
        for sign in (-1, 1):
            a, b = i, j
            while True:
                c, e = a-sign*dj, b+sign*di
                if not (0 <= c < len(y) and 0 <= e < len(x) and masks[z, c, e]):
                    break
                if di and dj and not (masks[z, c, b] and masks[z, a, e]):
                    break
                a, b = c, e
            ends.append(pos(z, a, b))
        spans.append((hypot(ends[1][0]-ends[0][0], ends[1][1]-ends[0][1])+pitch*hypot(di,dj), ends))
    length = sum(lengths)
    straight = hypot(pts[0][0]-pts[-1][0], pts[0][1]-pts[-1][1])
    neck = None
    if len(spans) >= 5:
        spans.sort(key=lambda v: v[0])
        neck = dict(mm=spans[0][0]*.0254, median=spans[len(spans)//2][0]*.0254, ends=spans[0][1])
    return dict(mm=length*.0254, direct=straight*.0254, vias=vias, pts=pts, neck=neck)
