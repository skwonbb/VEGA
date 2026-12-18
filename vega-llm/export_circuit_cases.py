"""
Export test cases that check the circuit (vega-circuit) against the Python
gateway semantics (predicate_rules.evaluate_condition) on E3 data.

Cases come from three sources:
  gt    the ground-truth condition of each sample's scenario (every sample)
  llm   every distinct condition written by an LLM (VEGA rules and AGA+
        minimizer step 1) in the given run directories, applied to samples
        of its scenario
  fuzz  random conditions of every kind and operator with thresholds placed
        at, just above and just below the value in the window (boundaries)

Output JSON: {"series": [...], "k": K, "windows": {sid: {"S","P"}},
              "cases": [{"sid", "src", "cond", "agg", "result", "defined"}],
              "unsupported": [...]}

Usage: python export_circuit_cases.py --samples data/runs/e3/samples.json \
         --runs-dirs data/runs/e3pilot data/runs/e3pilot2 data/runs/e3pilot3 \
         --out ../vega-circuit/test/testdata/e3_cases.json
"""

import argparse
import glob
import json
import os
import random
import sqlite3
from collections import defaultdict

from predicate_rules import (Condition, Rule, _flat, evaluate_condition, parse_decisions,
                             to_circuit, to_circuit_series)

SERIES = ["daily_steps", "nightly_sleep_minutes", "daily_resting_heart_rate",
          "hourly_heart_rate", "hourly_steps"]
K = 168
OPS = [">=", "<=", ">", "<", "=="]


def llm_conditions(dirs):
    """{scenario: set(condition)} from rule| and min1|agp| responses."""
    out = defaultdict(set)
    for d in dirs:
        for db in glob.glob(os.path.join(d, "*.sqlite")):
            con = sqlite3.connect(db)
            for key, text in con.execute(
                    "SELECT key, text FROM responses WHERE key LIKE 'rule|%' OR key LIKE 'min1|agp|%'"):
                scen = next((p for p in key.split("|") if p.startswith("S") and p[1:].isdigit()), None)
                if scen is None or not text:
                    continue
                rule = parse_decisions(text, SERIES)[0]
                out[scen].update(rule.conditions)
            con.close()
    return out


def fuzz_conditions(rec, rng, n):
    present = [f for f in SERIES if any(v is not None for v in _flat(rec.get(f, [])))]
    conds = []
    for _ in range(n):
        f = rng.choice(present)
        xs = [v for v in _flat(rec[f]) if v is not None]
        kind = rng.choice(["sum", "mean", "min", "max", "last", "count1", "count2"])
        op = rng.choice(OPS)
        if kind in ("sum", "min", "max", "last"):
            v = {"sum": sum(xs), "min": min(xs), "max": max(xs),
                 "last": _flat(rec[f])[-1] if _flat(rec[f])[-1] is not None else xs[-1]}[kind]
            thr = v + rng.choice([0, 1, -1, 0.5, -0.5, 0, 0])
            conds.append(Condition("agg", agg=kind, field=f, op=op, thr=thr))
        elif kind == "mean":
            m = sum(xs) / len(xs)
            thr = round(m, 2) + rng.choice([0, 0.01, -0.01, 0])
            if rng.random() < 0.3:
                thr = float(round(m))
            conds.append(Condition("agg", agg="mean", field=f, op=op, thr=round(thr, 2)))
        else:
            t1 = (f, rng.choice(OPS), rng.choice(xs) + rng.choice([0, 0.5, -0.5]))
            terms = [t1]
            if kind == "count2":
                same_len = [g for g in present if len(_flat(rec[g])) == len(_flat(rec[f])) and g != f]
                if same_len:
                    g = rng.choice(same_len)
                    ys = [v for v in _flat(rec[g]) if v is not None]
                    terms.append((g, rng.choice(OPS), rng.choice(ys)))
            probe = Condition("count", terms=tuple(terms), op=">=", thr=0)
            cnt = _count(probe, rec)
            conds.append(Condition("count", terms=tuple(terms), op=op,
                                   thr=max(0, cnt + rng.choice([0, 1, -1]))))
    return conds


def _count(cond, rec):
    cols = [_flat(rec.get(f, [])) for f, _, _ in cond.terms]
    from predicate_rules import OPS as PY_OPS
    return sum(1 for i in range(len(cols[0]))
               if all(c[i] is not None for c in cols)
               and all(PY_OPS[o](c[i], t) for c, (_, o, t) in zip(cols, cond.terms)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", default="data/runs/e3/samples.json")
    ap.add_argument("--runs-dirs", nargs="*", default=[])
    ap.add_argument("--llm-per-cond", type=int, default=20)
    ap.add_argument("--fuzz-samples", type=int, default=600)
    ap.add_argument("--fuzz-per-sample", type=int, default=3)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rng = random.Random(a.seed)

    from lifesnaps_data import SCENARIOS_E3
    gt = {s["id"]: Rule.parse_condition(s["condition"]) for s in SCENARIOS_E3}
    samples = json.load(open(a.samples, encoding="utf-8"))
    by_scen = defaultdict(list)
    for sid, s in sorted(samples.items()):
        by_scen[s["scenario"]].append(sid)

    windows, cases, unsupported = {}, [], []

    def add(sid, cond, src):
        rec = samples[sid]["record"]
        agg = to_circuit(cond, SERIES)
        if agg is None:
            unsupported.append({"src": src, "cond": cond.text()})
            return
        r = evaluate_condition(cond, rec)
        if sid not in windows:
            S, P = to_circuit_series(rec, SERIES, K)
            windows[sid] = {"S": S, "P": P}
        cases.append({"sid": sid, "src": src, "cond": cond.text(), "agg": agg,
                      "result": int(bool(r)), "defined": int(r is not None)})

    for sid, s in samples.items():
        add(sid, gt[s["scenario"]], "gt")
    for scen, conds in sorted(llm_conditions(a.runs_dirs).items()):
        for c in sorted(conds, key=lambda c: c.text()):
            for sid in rng.sample(by_scen[scen], min(a.llm_per_cond, len(by_scen[scen]))):
                add(sid, c, "llm")
    for sid in rng.sample(sorted(samples), min(a.fuzz_samples, len(samples))):
        for c in fuzz_conditions(samples[sid]["record"], rng, a.fuzz_per_sample):
            add(sid, c, "fuzz")

    # Undefined cases: the condition's series is entirely missing.
    for sid in rng.sample(sorted(samples), 100):
        rec = {f: [[None] * len(d) if isinstance(d, list) else None for d in v]
               if v and isinstance(v[0], list) else [None] * len(v)
               for f, v in samples[sid]["record"].items()}
        esid = sid + "|empty"
        samples[esid] = {**samples[sid], "record": rec}
        f = next(iter(rec))
        for agg in ("sum", "mean", "min", "max", "last"):
            add(esid, Condition("agg", agg=agg, field=f, op=rng.choice(OPS), thr=rng.randint(0, 9000)), "empty")
        add(esid, Condition("count", terms=((f, "<", 5000),), op="==", thr=0), "empty")

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump({"series": SERIES, "k": K, "windows": windows, "cases": cases,
               "unsupported": unsupported}, open(a.out, "w"))
    cnt = defaultdict(int)
    for c in cases:
        cnt[(c["src"], c["agg"]["kind"], c["defined"])] += 1
    print(f"cases {len(cases)}  windows {len(windows)}  unsupported {len(unsupported)}")
    for k in sorted(cnt):
        print("  src=%s kind=%d defined=%d: %d" % (k + (cnt[k],)))
    for u in unsupported[:10]:
        print("  unsupported:", u)


if __name__ == "__main__":
    main()
