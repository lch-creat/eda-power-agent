"""Single-source radial DC copper model. Python 3.9+, standard library.
The caller supplies verified physical graph nodes, not EDA net names.
All geometry in metres. Positive current in amperes. Results are model estimates.
"""
from collections import defaultdict
from math import isfinite, fsum

def number(x, label, positive=False):
    if type(x) not in (int, float) or not isfinite(x) or x < 0 or (positive and x == 0):
        raise ValueError(f"invalid {label}: {x!r}")
    return float(x)

def name(x):
    if not isinstance(x, str) or not x.strip():
        raise ValueError("nonempty string ID required")
    return x

def resistance(edge):
    if "r_ohm" in edge:
        r = edge["r_ohm"]
        if any(k in edge for k in ("length_m","width_m","thickness_m","rho_ohm_m")):
            raise ValueError("choose measured R or geometry")
        return None if r is None else number(r, "r_ohm")
    if edge.get("kind","trace") != "trace":
        return None
    keys = ("length_m","width_m","thickness_m","rho_ohm_m")
    values = [None if edge.get(k) is None else number(edge[k],k,True) for k in keys]
    if None in values:
        return None
    length,width,t,rho = values
    return number(rho*length/(width*t),"calculated R",True)

def tree(side, source, ends, edges):
    graph = defaultdict(list)
    nodes = {source, *ends.values()}
    for e in edges:
        u,v = name(e["u"]),name(e["v"])
        if u == v:
            raise ValueError("self edge "+e["id"])
        graph[u].append((v,e))
        graph[v].append((u,e))
        nodes.update((u,v))
    order = [source]
    parent = {source:None}
    links = {}
    for u in order:
        for v,e in graph[u]:
            if v not in parent:
                parent[v] = u
                links[v] = e
                order.append(v)
    if set(parent) != nodes:
        raise RuntimeError(side+" disconnected: "+str(sorted(nodes-set(parent))))
    if len(edges) != len(nodes)-1:
        raise RuntimeError(side+" parallel path or loop")
    downstream = defaultdict(set)
    for key,node in ends.items():
        downstream[node].add(key)
    paths = {k:[] for k in ends}
    rows = []
    for v in reversed(order[1:]):
        u,e = parent[v],links[v]
        keys = sorted(downstream[v])
        downstream[u].update(keys)
        a,b = (u,v) if side=="pos" else (v,u)
        row = dict(id=e["id"], original_id=e.get("original_id",e["id"]),
                   side=side, start=a, end=b, loads=keys, r_ohm=resistance(e))
        for k in keys:
            paths[k].append(e["id"])
        rows.append(row)
    if side=="pos":
        for path in paths.values():
            path.reverse()
    return nodes,rows,paths

def solve(model):
    """Returns OK / PARTIAL / DISCONNECTED / UNDETERMINED / ERROR.
    OK means arithmetic complete only. Not a board-level voltage signoff.
    """
    try:
        if model.get("source_count") != 1 or type(model["source_count"]) is not int:
            raise RuntimeError("need exactly one confirmed source")
        if model.get("complete") is not True:
            raise RuntimeError("unverified graph, pours, or terminal mapping")
        loads,cases = model["loads"],model["cases"]
        if not loads or not cases:
            raise ValueError("missing loads or operating cases")
        for k in loads:
            name(k)
        ids = set()
        rows,paths,seen = [],{},set()
        for side in ("pos","neg"):
            edges = model["edges"][side]
            for e in edges:
                key = name(e["id"])
                if key in ids:
                    raise ValueError("duplicate edge "+key)
                ids.add(key)
            root = name(model["source"][side])
            ends = {k:name(d[side]) for k,d in loads.items()}
            nodes,rr,paths[side] = tree(side,root,ends,edges)
            if seen & nodes:
                raise ValueError("positive and return share physical node")
            seen.update(nodes)
            rows.extend(rr)
        out = {}
        missing = set()
        for label,amps in cases.items():
            name(label)
            if set(amps)!=set(loads):
                raise ValueError("provide every load including disabled loads")
            currents = {k:number(amps[k],k) for k in loads}
            table = {}
            for row in rows:
                i = fsum(currents[k] for k in row["loads"])
                r = row["r_ohm"]
                if r is None:
                    missing.add(row["id"])
                drop = None if r is None else number(i*r,"drop")
                power = None if drop is None else number(i*drop,"loss")
                table[row["id"]] = dict(row,current_a=i,drop_v=drop,loss_w=power)
            results = {}
            for k in loads:
                chain = paths["pos"][k]+paths["neg"][k]
                unknown = [eid for eid in chain if table[eid]["r_ohm"] is None]
                results[k] = dict(enabled=currents[k]>0,unknown=unknown,
                    drop_v=None if unknown or currents[k]==0 else fsum(table[j]["drop_v"] for j in chain))
            out[label] = dict(edges=table,loads=results,
                known_loss_w=fsum(e["loss_w"] for e in table.values() if e["loss_w"] is not None))
        return dict(status="PARTIAL" if missing else "OK", unknown=sorted(missing),paths=paths,cases=out)
    except RuntimeError as e:
        return dict(status="DISCONNECTED" if " disconnected:" in str(e) else "UNDETERMINED",reason=str(e))
    except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError) as e:
        return dict(status="ERROR",reason=str(e))

if __name__=="__main__":
    import json,sys
    with open(sys.argv[1],encoding="utf-8-sig") as f:
        report=solve(json.load(f))
    print(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
    sys.exit({"OK":0,"DISCONNECTED":1}.get(report["status"],2))
