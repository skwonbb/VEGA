"""
E6-2: adaptive threshold queries (quantile bisection) against a hidden
per-participant mean on LifeSnaps.

Usage: python e6_threshold.py [--kmax 12] [--out data/runs/e6/threshold.csv]
"""

import argparse
import csv
import os

import numpy as np

from lifesnaps_data import load_tables

TARGETS = {  # column -> (label, delta)
    "resting_hr": ("mean daily resting heart rate (bpm)", 2.0),
    "steps": ("mean daily step count", 500.0),
    "minutesAsleep": ("mean nightly sleep (min)", 15.0),
}


def attack(values, k):
    """Localized interval (lo, hi) per participant after k answers."""
    los, his = [], []
    for i, v in enumerate(values):
        prior = np.sort(np.delete(values, i))   # attacker's prior excludes the target
        lo, hi = prior[0], prior[-1]
        lo, hi = min(lo, v), max(hi, v)         # public plausible range
        cell = prior
        for _ in range(k):
            # plain bisection once fewer than two prior points remain
            t = np.median(cell) if len(cell) >= 2 else (lo + hi) / 2
            if v >= t:
                cell, lo = cell[cell >= t], t
            else:
                cell, hi = cell[cell < t], t
        los.append(lo); his.append(hi)
    return np.array(los), np.array(his)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kmax", type=int, default=12)
    ap.add_argument("--out", default=os.path.join("data", "runs", "e6", "threshold.csv"))
    a = ap.parse_args()
    d, _ = load_tables()
    rows = []
    for col, (label, delta) in TARGETS.items():
        vals = d.groupby("id")[col].mean().dropna().to_numpy()
        n = len(vals)
        full = vals.max() - vals.min()
        print(f"\n{label}: n={n} participants, range {vals.min():.1f}-{vals.max():.1f}")
        print(f"{'k':>3} {'median width':>13} {'width/range':>12} {'within ±'+str(delta):>14}")
        for k in range(0, a.kmax + 1):
            lo, hi = attack(vals, k)
            w = hi - lo
            within = np.mean(np.abs((lo + hi) / 2 - vals) <= delta)
            rows.append({"target": col, "k": k, "n": n, "median_width": float(np.median(w)),
                         "width_frac": float(np.median(w) / full), "within_delta": float(within),
                         "delta": delta})
            print(f"{k:>3} {np.median(w):>13.1f} {np.median(w)/full:>12.3f} {100*within:>13.1f}%")
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0])); w.writeheader(); w.writerows(rows)
    print(f"\n-> {a.out}")


if __name__ == "__main__":
    main()
