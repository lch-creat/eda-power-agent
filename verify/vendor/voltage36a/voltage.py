"""Voltage window and one-variable current bounds, for trusted radial_dc output.
SI units. Fixed source window independent of load. No remote sense or thermal model.
"""
from math import isfinite,fsum

def val(x):
    if type(x) not in (int,float) or not isfinite(x) or x<0:
        raise ValueError("expected nonnegative finite value")
    return float(x)

def window(w):
    if not isinstance(w,(list,tuple)) or len(w)!=2:raise ValueError("window [min,max]")
    a,b=map(val,w)
    if b<=0 or a>b:raise ValueError("invalid voltage window")
    return a,b

def evaluate(report,model,spec):
    try:
        if report["status"]!="OK" or report.get("unknown") or model.get("complete") is not True:
            return dict(status="UNDETERMINED",reason="incomplete electrical model")
        if spec["feedback"] not in ("none","local_pad") or model["source_count"]!=1:
            return dict(status="UNDETERMINED",reason="unsupported source or feedback")
        low,high=window(spec["source_v"])
        windows={k:window(w) for k,w in spec["limits_v"].items()}
        target=spec["vary"]
        if target not in windows or set(windows)!=set(model["loads"]):raise ValueError("load IDs")
        if set(report["cases"])!=set(model["cases"]) or not model["cases"]:raise ValueError("case IDs")
        cases={}
        for key,case in report["cases"].items():
            currents={k:val(v) for k,v in model["cases"][key].items()}
            if set(currents)!=set(windows):raise ValueError("currents")
            x=currents[target]
            edges=case["edges"]
            paths=report["paths"]
            constraints=[]
            def limit(tag,b,k):
                # k*x <= b. Keep lower bounds when k < 0.
                if not isfinite(b) or not isfinite(k):raise ValueError("overflow")
                if k==0:
                    if b < -1e-12:constraints.append((tag,"impossible",None))
                    return
                z=b/k
                if not isfinite(z):raise ValueError("bound overflow")
                constraints.append((tag,"max" if k>0 else "min",z))
            def fixed(e):
                return fsum(currents[i] for i in e["loads"] if i!=target)
            if spec.get("source_max_a") is not None:
                limit("source",val(spec["source_max_a"])-fsum(i for k,i in currents.items() if k!=target),1)
            for eid,cap in spec.get("edge_max_a",{}).items():
                e=edges[eid]
                limit("edge:"+eid,val(cap)-fixed(e),int(target in e["loads"]))
            loads={}
            for lid,(vmin,vmax) in windows.items():
                trail=paths["pos"][lid]+paths["neg"][lid]
                if len(trail)!=len(set(trail)):raise ValueError("repeated edge")
                parts=[edges[i] for i in trail]
                if any(lid not in e["loads"] for e in parts):raise ValueError("inconsistent route")
                r=fsum(val(e["r_ohm"]) for e in parts if target in e["loads"])
                d=fsum(val(e["r_ohm"])*fixed(e) for e in parts)
                enabled=currents[lid]>0
                if enabled or lid==target:
                    limit(lid+":min_v",low-d-vmin,r)
                    limit(lid+":max_v",vmax-high+d,-r)
                drop=d+r*x
                if not isfinite(drop):raise ValueError("voltage overflow")
                if enabled and abs(drop-val(case["loads"][lid]["drop_v"]))>1e-10:
                    raise ValueError("model/report mismatch")
                margin=min(low-drop-vmin,vmax-high+drop)
                loads[lid]=dict(status=("PASS" if margin>=-1e-12 else "FAIL") if enabled else "OFF",
                    drop_v=drop if enabled else None,window_v=[low-drop,high-drop] if enabled else None,
                    margin_low_v=low-drop-vmin if enabled else None,margin_high_v=vmax-high+drop if enabled else None,
                    slope_ohm=r,fixed_drop_v=d)
            upper=min((z for _,op,z in constraints if op=="max"),default=None)
            lower=max([0.0]+[z for _,op,z in constraints if op=="min"])
            valid=not any(op=="impossible" for _,op,_ in constraints) and (upper is None or (upper>0 and upper+1e-12>=lower))
            bound=dict(status="NO_FEASIBLE_ON" if not valid else ("CONDITIONAL" if upper is not None else "NO_FINITE_BOUND"),
                min_a=lower if valid else None,max_a=upper if valid else None,
                binding=[t for t,op,z in constraints if op=="max" and abs(z-upper)<1e-10] if valid else [],
                constraints=constraints,delta_to_max_a=upper-x if valid and upper is not None else None)
            cases[key]=dict(loads=loads,on_interval=bound,now_a=x)
        return dict(status="COMPUTED",cases=cases)
    except (KeyError,IndexError,ValueError,ArithmeticError,TypeError,AttributeError) as exc:
        return dict(status="ERROR",reason=str(exc))

if __name__=="__main__":
    import sys,json
    from radial_dc import solve
    def read(f):
        with open(f,encoding="utf-8-sig") as stream:return json.load(stream)
    model=read(sys.argv[1])
    result=evaluate(solve(model),model,read(sys.argv[2]))
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    sys.exit(0 if result["status"]=="COMPUTED" else 2)
