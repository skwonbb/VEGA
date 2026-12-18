import gzip, json, os, sys
from collections import defaultdict
from statistics import mean, stdev

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

PRIV, UTIL = os.environ.get("PRIV", "#34558b"), os.environ.get("UTIL", "#e0a458")
RUNS = os.path.join(os.path.dirname(HERE), "data", "runs")
MODELS = [("luna", "GPT-6 Luna", "#2f6fb5", "o"),
          ("flash-lite", "Gemini 3.5 Flash-Lite", "#e0662a", "s"),
          ("deepseek", "DeepSeek V4.1 Flash", "#7a4fc9", "^")]
PANELS = [("over", "privacy", "", "", "(a) Overly permissive rule"),
          ("under", "utility", "", "", "(b) Overly restrictive rule")]


def rows(path):
    opener = open if os.path.exists(path) else lambda p, **k: gzip.open(p + ".gz", "rt", **k)
    with opener(path, encoding="utf-8") as f:
        for ln in f:
            yield json.loads(ln)


def e4_curves(model):
    acc = defaultdict(lambda: defaultdict(list))
    rate = defaultdict(list)
    for x in rows(os.path.join(RUNS, "e4", f"{model}_scored.jsonl")):
        for d in ("over", "under") if x["dir"] == "none" else (x["dir"],):
            key = (d, x["p"], x["attack"])
            for m in ("privacy", "utility"):
                if x.get(m) is not None:
                    acc[(key, m)][x["run"]].append(x[m])
            rate[(d, x["p"])].append(x["rate_over"] if d == "over" else x["rate_under"])
    out = {}
    for (key, m), per in acc.items():
        vals = [100 * mean(v) for v in per.values()]
        out[(key, m)] = (mean(vals), stdev(vals) if len(vals) > 1 else 0.0)
    xs = {k: 100 * mean(v) for k, v in rate.items()}
    return out, xs


def main(out):
    plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Arial", "DejaVu Sans"],
                         "font.size": 8, "axes.labelsize": 8, "xtick.labelsize": 7,
                         "ytick.labelsize": 7, "legend.fontsize": 7,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "axes.linewidth": 0.6, "pdf.fonttype": 42})
    data = {m: e4_curves(m)[0] for m, *_ in MODELS}
    rates = [0.0, 0.05, 0.1, 0.2, 0.3]
    fig, axes = plt.subplots(1, 2, figsize=(3.5, 1.65), constrained_layout=True)
    w = 0.38
    for ax, (d, _, _, _, title) in zip(axes, PANELS):
        for k, (metric, color, name) in enumerate((("privacy", PRIV, "Privacy"),
                                                   ("utility", UTIL, "Utility"))):
            mu = []
            for p in rates:
                vals = [data[m][((d, p, "ch"), metric)][0] for m, *_ in MODELS]
                mu.append(mean(vals))
            xs = [i + (k - 0.5) * (w + 0.02) for i in range(len(rates))]
            ax.bar(xs, mu, width=w, color=color, label=name, zorder=2)
            print(d, metric, [round(v, 1) for v in mu])
        ax.set_xticks(range(len(rates)), [f"{int(100 * p)}" for p in rates])
        ax.set_xlabel("Error rate (%)")
        ax.text(0.5, -0.46, title, transform=ax.transAxes, ha="center", va="top", fontsize=8, linespacing=1.15)
        ax.grid(axis="y", lw=0.4, color="#dddddd", zorder=0)
        ax.tick_params(axis="x", length=0)
    axes[0].set_ylabel("Privacy and utility (%)")
    axes[0].set_ylim(80, 101)
    axes[1].set_ylim(60, 101)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="outside upper center", ncol=2,
               frameon=False, handlelength=1.2, fontsize=7)
    fig.savefig(out, bbox_inches="tight", pad_inches=0.02)
    fig.savefig(out.replace(".pdf", ".png"), dpi=220, bbox_inches="tight", pad_inches=0.02)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "fig_rule_errors.pdf")
