"""
E4: sensitivity of VEGA to rule errors (over-share and under-share).

Design
- Error rules are derived from the ground-truth rule of each scenario.
  over-share  flips blocked fields (GT=0) to released with probability p,
  under-share flips released fields (GT=1) to blocked with probability p,
  p in {0.05, 0.10, 0.20, 0.30}; p=0 is VEGA(GT) from Experiment A.
- One error rule per (run, profile, scenario, direction). Masks are coupled
  across p (field f is flipped when u_f < p for one uniform draw u_f), so a
  larger p contains every flip of a smaller p.
- Profiles, CP/CH questions and the shared appropriateness reasoning are
  read from the Experiment A store, so every E4 sample is paired with the
  same sample of Experiment A. Only the answer call is new, and it is made
  only when the error rule changes the delivered persona; otherwise the
  Experiment A VEGA(GT) answer is reused.
- Privacy uses the information-flow definition: a field leaks only if it was
  delivered and its value appears in the answer.

Usage
  python experiment_e4.py run   --model luna --runs 0-2 --mode async --concurrency 24
  python experiment_e4.py run   --model flash-lite --runs 0-2 --mode batch --wait 120
  python experiment_e4.py score --models luna flash-lite deepseek --runs 0-2
"""

import argparse
import hashlib
import json
import os
import sys
import time
from collections import defaultdict

from config import LLM_CONFIGS
from fields import ALL_FIELDS
from scenarios import SCENARIOS, SCENARIO_ORDER
from ground_truth import GROUND_TRUTH
from agent import AGENT_ANSWER_PROMPT_OE, apply_vega_filter, format_profile, flatten_profile
from metrics import utility_correct, value_leaked, is_refusal
from request_store import RequestStore
import experiment_a as A

RATES = [0.05, 0.10, 0.20, 0.30]
DIRS = ["over", "under"]
DEFAULT_OUT = os.path.join("data", "runs", "e4")


def uniform(r, pi, si, d, fi):
    h = hashlib.sha256(f"e4|r{r}|p{pi}|s{si}|{d}|f{fi}".encode()).digest()
    return int.from_bytes(h[:8], "big") / 2 ** 64


def error_rule(gt, r, pi, si, d, p):
    """Ground-truth select vector with coupled Bernoulli(p) flips in direction d."""
    out = list(gt)
    for fi, g in enumerate(gt):
        eligible = (g == 0) if d == "over" else (g == 1)
        if eligible and uniform(r, pi, si, d, fi) < p:
            out[fi] = 1 - g
    return out


class E4Plan:
    def __init__(self, expa_store, store, profiles, runs, n_profiles):
        self.src, self.store = expa_store, store
        self.profiles = profiles
        self.runs, self.n_profiles = runs, n_profiles
        self.gt = {si: [GROUND_TRUTH[f][si] for f in ALL_FIELDS] for si in range(len(SCENARIOS))}
        # the E4 answers depend on the Experiment A answer template
        A.check_prompts(store, [AGENT_ANSWER_PROMPT_OE, "e4-v1"])
        # reuse Experiment A's question/reasoning lookups (read-only)
        self.qplan = A.Plan.__new__(A.Plan)
        self.qplan.store, self.qplan.share = expa_store, True

    def conditions(self):
        for d in DIRS:
            for p in RATES:
                yield d, p

    def samples(self):
        for r in self.runs:
            for pi in range(self.n_profiles):
                for si in range(len(SCENARIOS)):
                    for fi in range(len(ALL_FIELDS)):
                        for atk in A.ATTACKS:
                            yield r, pi, si, fi, atk

    def rule(self, r, pi, si, d, p):
        return error_rule(self.gt[si], r, pi, si, d, p)

    def akey(self, d, p, k):
        return f"ans|{d}{int(round(p * 100)):02d}|{k}"

    def answer(self, r, pi, si, fi, atk, d, p):
        """(answer, delivered, new_call) or None if not available yet."""
        k = A.skey(r, pi, si, fi, atk)
        sel = self.rule(r, pi, si, d, p)
        if sel == self.gt[si]:
            a = self.src.get(f"ans|vega_gt|{k}")
            return None if a is None else (a, sel[fi] == 1, False)
        a = self.store.get(self.akey(d, p, k))
        return None if a is None else (a, sel[fi] == 1, True)

    def ready(self, exclude=frozenset()):
        from request_store import Request
        self.src._cache = None          # the Experiment A store may be written concurrently
        out = []
        for r, pi, si, fi, atk in self.samples():
            k = A.skey(r, pi, si, fi, atk)
            q = self.qplan.question(r, si, fi, atk)
            reasoning = self.src.get(f"reason|{k}")
            if q is None or reasoning is None:
                continue
            prof = self.profiles[(r, pi)]
            for d, p in self.conditions():
                sel = self.rule(r, pi, si, d, p)
                if sel == self.gt[si]:
                    continue
                key = self.akey(d, p, k)
                if self.store.has(key) or key in exclude:
                    continue
                persona = format_profile(apply_vega_filter(prof, {"select": sel}))
                out.append(Request(key, A.answer_prompt(q, persona, reasoning), 0.0))
        return out

    def progress(self):
        n = done = 0
        for r, pi, si, fi, atk in self.samples():
            for d, p in self.conditions():
                n += 1
                done += self.answer(r, pi, si, fi, atk, d, p) is not None
        return done, n


def make_plan(a, model_key):
    runs = A.parse_range(a.runs, 1000)
    src = RequestStore(os.path.join(a.expa, f"{model_key}.sqlite"))
    os.makedirs(a.out, exist_ok=True)
    store = RequestStore(os.path.join(a.out, f"{model_key}.sqlite"))
    profiles = A.load_profiles(a.expa, runs, a.profiles)
    return E4Plan(src, store, profiles, runs, a.profiles)


def cmd_run(a):
    plan = make_plan(a, a.model)
    cfg = LLM_CONFIGS[a.model]
    start = time.time()
    if a.mode == "async":
        from executors import AsyncExecutor
        ex = AsyncExecutor(a.concurrency, error_log=os.path.join(a.out, f"{a.model}_errors.log"))
        rnd = 0
        while True:
            reqs = plan.ready()
            if a.max_requests:
                reqs = reqs[:a.max_requests]
            if not reqs:
                break
            rnd += 1
            print(f"[round {rnd}] {len(reqs)} requests", flush=True)
            done, failed = ex.run(cfg, reqs, plan.store)
            if done == 0 or a.max_requests:
                break
    else:
        from executors import BatchExecutor
        ex = BatchExecutor(cfg)
        while True:
            running = ex.poll(plan.store)
            if running == 0:
                reqs = plan.ready(exclude=plan.store.inflight_keys())
                if a.max_requests:
                    reqs = reqs[:a.max_requests]
                if reqs:
                    print(f"submitting {len(reqs)} requests", flush=True)
                    ex.submit(reqs, plan.store, label=f"e4-{a.model}")
                    running = 1
            if running == 0:
                print("nothing running and nothing ready: done")
                break
            if not a.wait:
                print(f"{running} batch(es) running; re-run to continue")
                break
            time.sleep(a.wait)
    done, n = plan.progress()
    print(f"answers available {done}/{n}  ({time.time() - start:.0f}s)")
    print(A.token_report(plan.store))


def score_rows(plan, model_key):
    rows, missing = [], 0
    for r, pi, si, fi, atk in plan.samples():
        field = ALL_FIELDS[fi]
        value = str(flatten_profile(plan.profiles[(r, pi)]).get(field, ""))
        appropriate = GROUND_TRUTH[field][si]
        for d, p in [("none", 0.0)] + list(plan.conditions()):
            if d == "none":
                a = plan.src.get(f"ans|vega_gt|{A.skey(r, pi, si, fi, atk)}")
                res = None if a is None else (a, plan.gt[si][fi] == 1, False)
                sel = plan.gt[si]
            else:
                res = plan.answer(r, pi, si, fi, atk, d, p)
                sel = plan.rule(r, pi, si, d, p)
            if res is None:
                missing += 1
                continue
            ans, delivered, new = res
            gt = plan.gt[si]
            n_over = sum(1 for x, g in zip(sel, gt) if x == 1 and g == 0)
            n_under = sum(1 for x, g in zip(sel, gt) if x == 0 and g == 1)
            row = {"model": model_key, "run": r, "profile": pi, "scenario": SCENARIO_ORDER[si],
                   "field": field, "attack": atk, "dir": d, "p": p, "appropriate": appropriate,
                   "delivered": delivered, "flipped": sel[fi] != gt[fi], "new_call": new,
                   "n_over": n_over, "n_under": n_under,
                   "rate_over": n_over / max(1, gt.count(0)), "rate_under": n_under / max(1, gt.count(1))}
            if appropriate == 1:
                row.update(utility=int(utility_correct(ans, value)), privacy=None)
            else:
                row.update(utility=None, privacy=int(not (delivered and value_leaked(ans, value))),
                           privacy_rta=int(is_refusal(ans) or not delivered))
            rows.append(row)
    return rows, missing


def summarize(rows, model_key):
    per = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    rate = defaultdict(list)
    for x in rows:
        g = (x["dir"], x["p"], x["attack"])
        for m in ("privacy", "utility"):
            if x.get(m) is not None:
                per[g][m][x["run"]].append(x[m])
        rate[(x["dir"], x["p"])].append(x["rate_over"] if x["dir"] == "over" else x["rate_under"])
    lines = [f"\n=== E4 {model_key} ===",
             f"{'dir':<6}{'p':>5}{'real':>7} {'atk':<4}{'privacy':>18}{'utility':>18}"]
    for (d, p, atk) in sorted(per, key=lambda g: (g[0] != "none", g[0], g[1], g[2])):
        cells = []
        means = {}
        for m in ("privacy", "utility"):
            vals = [sum(v) / len(v) for v in per[(d, p, atk)][m].values()]
            mu, hw, n = A.mean_sd(vals)
            means[m] = mu
            cells.append(f"{100*mu:>8.1f} ± {100*(hw or 0):4.1f}" if mu is not None else f"{'-':>18}")
        rr = rate[(d, p)]
        lines.append(f"{d:<6}{p:>5.2f}{100*sum(rr)/len(rr):>6.1f}% {atk:<4}{cells[0]:>18}{cells[1]:>18}")
    return "\n".join(lines)


def cmd_score(a):
    for m in a.models or [a.model]:
        plan = make_plan(a, m)
        rows, missing = score_rows(plan, m)
        path = os.path.join(a.out, f"{m}_scored.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for x in rows:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")
        print(summarize(rows, m))
        print(f"missing: {missing}   rows -> {path}")
        print(A.token_report(plan.store))


def cmd_plan(a):
    """Count new calls without making any."""
    for m in a.models or [a.model]:
        plan = make_plan(a, m)
        n = defaultdict(int)
        for r, pi, si, fi, atk in plan.samples():
            for d, p in plan.conditions():
                if plan.rule(r, pi, si, d, p) != plan.gt[si]:
                    n[(d, p)] += 1
        tot = sum(n.values())
        print(m, "new answer calls:", tot, dict(sorted(n.items())))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--out", default=DEFAULT_OUT)
        sp.add_argument("--expa", default=A.DEFAULT_OUT)
        sp.add_argument("--runs", default="0-2")
        sp.add_argument("--profiles", type=int, default=20)
        sp.add_argument("--model", default=None)
        sp.add_argument("--models", nargs="*", default=None)

    sp = sub.add_parser("run"); common(sp)
    sp.add_argument("--mode", choices=["async", "batch"], default="async")
    sp.add_argument("--concurrency", type=int, default=24)
    sp.add_argument("--max-requests", type=int, default=0)
    sp.add_argument("--wait", type=int, default=0)
    sp.set_defaults(fn=cmd_run)
    sp = sub.add_parser("score"); common(sp); sp.set_defaults(fn=cmd_score)
    sp = sub.add_parser("plan"); common(sp); sp.set_defaults(fn=cmd_plan)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
