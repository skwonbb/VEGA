import csv
import os
import sqlite3
import sys
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
RUNS = os.path.join(os.path.dirname(HERE), "data", "runs", "expA")
MODELS = [("luna", "GPT"), ("flash-lite", "Gemini"), ("deepseek", "DeepSeek")]
# USD per 1M tokens (input, output), standard tier list prices, December 2026
PRICE = {"luna": (0.10, 0.50), "flash-lite": (0.30, 2.50), "deepseek": (0.24, 0.96)}
AGENT, MINIM = "#cfd3d8", "#b5523b"
PANELS = os.environ.get("PANELS", "2")


def usage(model):
    tok, n = defaultdict(lambda: [0, 0]), 0
    path = os.path.join(RUNS, f"{model}.sqlite")
    if os.path.exists(path):
        db = sqlite3.connect(path)
        for key, i, o in db.execute("SELECT key, input_tokens, output_tokens FROM responses"):
            p = key.split("|")
            kind = f"ans_{p[1]}" if p[0] == "ans" else p[0]
            tok[kind][0] += i or 0
            tok[kind][1] += o or 0
            n += kind == "reason"
        db.close()
    else:
        with open(os.path.join(RUNS, "token_usage.csv"), encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["model"] == model:
                    tok[r["kind"]] = [int(r["input_tokens"]), int(r["output_tokens"])]
                    n += int(r["calls"]) if r["kind"] == "reason" else 0
    return tok, n


def per_request(model):
    tok, n = usage(model)
    pin, pout = PRICE[model]

    def part(kinds):
        i = sum(tok[k][0] for k in kinds) / n
        o = sum(tok[k][1] for k in kinds) / n
        return i + o, (i * pin + o * pout) / 1e3

    airgap = {"agent": part(["reason", "ans_airgap"]), "min": part(["min1", "min2"]),
              "rule": (0.0, 0.0)}
    vega = {"agent": part(["reason", "ans_vega_llm"]), "min": (0.0, 0.0), "rule": part(["rule"])}
    return airgap, vega


def draw(ax, data, j, fmt, top):
    w, gap = 0.36, 0.02
    for g, (m, _) in enumerate(MODELS):
        air, veg = data[m]
        xa, xv = g - (w + gap) / 2, g + (w + gap) / 2
        for x, d in ((xa, air), (xv, veg)):
            ax.bar(x, d["agent"][j], w, color=AGENT, edgecolor="white", linewidth=0.6)
            ax.bar(x, d["min"][j], w, bottom=d["agent"][j], color=MINIM, edgecolor="white",
                   linewidth=0.6)
        ta = sum(air[k][j] for k in air)
        tv = sum(veg[k][j] for k in veg)
        pad = 0.035 * top
        ax.text(xa, ta + pad, f"{fmt(ta)}\n({ta / tv:.1f}$\\times$)", ha="center", va="bottom",
                fontsize=5.5, linespacing=1.3)
        ax.text(xv, tv + pad, fmt(tv), ha="center", va="bottom", fontsize=5.5)
        print(f"{m}[{j}]: AirGap {ta:.4g}  VEGA {tv:.4g}  ratio {ta / tv:.2f}")
    ticks, labels = [], []
    for g in range(len(MODELS)):
        ticks += [g - (w + gap) / 2, g + (w + gap) / 2]
        labels += ["AirGap", "VEGA"]
    ax.set_xticks(ticks, labels, fontsize=5, rotation=90)
    ax.tick_params(axis="x", length=0, pad=2)
    for g, (_, name) in enumerate(MODELS):
        ax.text(g, -0.36, name, transform=ax.get_xaxis_transform(), ha="center", va="top",
                fontsize=6)
    ax.set_ylim(0, top)
    ax.set_xlim(-0.5, len(MODELS) - 0.5)
    ax.grid(axis="y", linewidth=0.4, color="#e3e3e3")
    ax.set_axisbelow(True)


def main(out):
    plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Arial", "DejaVu Sans"],
                         "font.size": 8, "axes.labelsize": 8, "xtick.labelsize": 7,
                         "ytick.labelsize": 7, "legend.fontsize": 7,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "axes.linewidth": 0.6, "pdf.fonttype": 42})
    data = {m: per_request(m) for m, _ in MODELS}
    two = PANELS == "2"
    fig, axes = plt.subplots(1, 2 if two else 1, figsize=(3.5, 1.55),
                             constrained_layout=True, squeeze=False)
    axes = axes[0]
    draw(axes[0], data, 0, lambda v: f"{v:,.0f}", 4600)
    axes[0].set_ylabel("Tokens per request")
    for ax in axes:
        ax.tick_params(axis="y", labelsize=6)
        ax.yaxis.label.set_size(7)
    axes[0].yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
    if two:
        draw(axes[1], data, 1, lambda v: f"{v:.2f}", 4.2)
        axes[1].set_ylabel("USD per 1K requests")
        for ax, t in zip(axes, ("(a) Token usage", "(b) API cost")):
            ax.set_title(t, y=-0.73, fontsize=7)
    h = [plt.Rectangle((0, 0), 1, 1, color=MINIM), plt.Rectangle((0, 0), 1, 1, color=AGENT)]
    fig.legend(h, ["Minimizer calls", "Agent calls"], loc="outside upper center", ncol=2,
               frameon=False, handlelength=1.0, columnspacing=1.2, fontsize=6.5)
    fig.savefig(out + ".pdf", bbox_inches="tight", pad_inches=0.02)
    fig.savefig(out + ".png", dpi=300, bbox_inches="tight", pad_inches=0.02)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "fig_token_cost"))
