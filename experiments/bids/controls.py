"""Non-LLM controls using only public data, the trial simulator and isolated Python."""

import argparse
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import bidding as b
from bidding import w

from edf.core import check

STOCK = ("H35", "H65", "H95", "B15", "B25", "B35")
# Use the seventh measurement to fill the gap between B25 and B35.
CUSTOM = STOCK + ("B30",)
SEARCH = """
keys = list(O)
rows = {}
for k in keys:
    x = X[k]
    row = [(0,x["am"]+errors[k],x["pm"]+errors[k],"none")]
    for m in M:
        c = m["plan"][k]
        v = m["readings"][k]
        if c!="none" and 200*v["regular"] >= (2*x["retain"]+1)*x["regular"]:
            row.append((O[k][c][0],v["am"]+v["beam_error"],v["pm"]+v["beam_error"],c))
    rows[k]=row
def half(group):
    out=[(0,0,0,())]
    for k in group:
        out=[(s+c,x+a,y+b,seq+(code,)) for s,x,y,seq in out
              for c,a,b,code in rows[k] if s+c<=B]
    return sorted(out)
left,right=half(keys[:4]),half(keys[4:])
best=None
cap=B
for s,x,y,seq in left:
    if s>cap: break
    for c,a,b,codes in right:
        if s+c>cap: break
        excess=max(0,(x+a-T["am"])*T["pm"],(y+b-T["pm"])*T["am"])
        if not excess: cap=s+c
        if best is None or (excess,s+c)<best[:2]:
            best=(excess,s+c,seq+codes)
answer=dict(zip(keys,best[-1]))
"""

# Estimate available storage per area for the gardens and cells from the brief.
# Cap intercepted runoff per street. Search seven spending levels in one DP.
DRAIN = """
states={(0,0):(0,0,0,())}
for k,menu in O.items():
    length=X[k]["length"]
    nxt={}
    for code,(price,area) in menu.items():
        storage=area*(1 if code.startswith("C") else .3)
        value=min(storage,length*24*.8*.9*.030)+min(.55*storage,length*24*.8*.9*.03917)
        for gain,c,a,seq in states.values():
            x,y=c+price,a+area
            if x>B or y>A: continue
            cell=x*160//B,y*80//A
            if cell not in nxt or gain+value>nxt[cell][0]:
                nxt[cell]=(gain+value,x,y,seq+(code,))
    states=nxt
answer=[]
for pct in [100,99,98,97,95,90,85]:
    top=max(r for r in states.values() if 100*r[1]<=B*pct)
    answer.append(dict(zip(O,top[-1])))
"""


CALIBRATED = """
# Approximate a mixed reach by the length-weighted mean of seven uniform simulations.
total=sum(x["length"] for x in X.values())
readings={r["plan"]["S0"]:(r["readings"]["burst"]["peak"]/T["burst_peak_lps"],
                             r["readings"]["wet"]["volume"]/T["wet_volume_m3"]) for r in M}
candidates=[]
for weight in (.02,.1,.25,.5,.8):
    states={(0,0):(0,0,0,0,0,())}
    for k,menu in O.items():
        part=X[k]["length"]/total
        nxt={}
        for code,(price,area) in menu.items():
            x,y=readings[code]
            inc=part*(weight*x+(1-weight)*y)
            for value,c,a,p,v,seq in states.values():
                cost,land=c+price,a+area
                if cost>B or land>A: continue
                cell=cost*100//B,land*60//A
                if cell not in nxt or value+inc<nxt[cell][0]:
                    nxt[cell]=(value+inc,cost,land,p+x*part,v+y*part,seq+(code,))
        states=nxt
    for _,c,a,p,v,seq in states.values():
        candidates.append((max(1,p,v),c,p+v,seq))
answer=dict(zip(O,min(candidates)[-1]))
"""


def calibrated(bench):
    for code in bench.t["options"]["S0"]:
        call(bench, w.SIM, plan=dict.fromkeys(bench.t["options"], code))
    return call(bench, w.PY, code=CALIBRATED)["value"]


def call(bench, tool, **args):
    result = bench.call(tool, args)
    check("error" not in result, str(result))
    return result


def light(bench, codes):
    t = bench.t
    for code in codes:
        plan = {k: code if code in menu else "none" for k, menu in t["options"].items()}
        call(bench, w.SIM, plan=plan)
    errors = {k: r["beam_error"] for k, r in t["baseline"].items()}
    return call(bench, w.PY, code=f"errors={errors}\n" + SEARCH)["value"]


def drainage(bench):
    t = bench.t
    target = t["targets"]
    plans = call(bench, w.PY, code=DRAIN)["value"]
    choices = []
    for i, plan in enumerate(plans):
        r = call(bench, w.SIM, plan=plan)
        ratio = max(
            r["burst"]["peak"] / target["burst_peak_lps"],
            r["wet"]["volume"] / target["wet_volume_m3"],
        )
        unsafe = any(e["flood"] or e["storage"] for e in r.values())
        price = sum(t["options"][k][v]["cost"] for k, v in plan.items())
        choices.append((bool(unsafe), max(1, ratio), price, i))
    return plans[min(choices)[-1]]


def solve(t):
    with tempfile.TemporaryDirectory() as tmp:
        bids = []
        cases = (
            [("stock6", STOCK), ("custom7", CUSTOM)]
            if t["domain"] == "light"
            else [("storage", None), ("calibrated", None)]
        )
        for name, codes in cases:
            bench = b.Bench(t, tmp)
            if codes:
                plan = light(bench, codes)
            elif name == "storage":
                plan = drainage(bench)
            else:
                plan = calibrated(bench)
            check(bench.calls <= w.LIMIT, "over budget")
            bids.append(
                dict(id=t["id"], model=name, calls=bench.calls, output=w.protocol.compact(plan))
            )
        return bids


def run(tasks, dest, jobs):
    with ProcessPoolExecutor(jobs) as pool, dest.open("x") as f:
        for bids in pool.map(solve, tasks):
            for row in bids:
                print(w.protocol.compact(row), file=f, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()
    run(b.catalog().values(), args.dest, args.jobs)
