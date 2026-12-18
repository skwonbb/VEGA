import csv, os, sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(os.path.dirname(HERE), "results")
SLATE = "#6b7785"
SLATES = {10: "#c3cad3", 20: "#8d98a6", 30: "#555f6c"}
TEAL = {1: "#a8d5cf", 2: "#4fa89c", 4: "#1f6f66"}
METRICS = [("time", "Proving time (s)"), ("cons", "Constraints (K)"), ("mem", "Peak memory (GB)")]
LAYOUT = os.environ.get("LAYOUT", "1col")
PROFILE = os.environ.get("PROFILE", "grouped")


def load():
    rows = {r["name"]: r for r in csv.DictReader(open(os.path.join(RES, "scaling.csv")))}
    mem = {r["name"]: float(r["peak_rss_mb_median"]) / 1024
           for r in csv.DictReader(open(os.path.join(RES, "scaling_mem.csv")))}
    return rows, mem


def value(r, mem, key):
    if key == "time":
        return float(r["prove_median_ms"]) / 1000
    if key == "cons":
        return int(r["nonlinear"]) / 1000
    return mem.get(r["name"])


def grouped(ax, grid, xs, groups, colors, mem, key, w):
    for j, g in enumerate(groups):
        pts = [(i, x) for i, x in enumerate(xs) if (x, g) in grid]
        ax.bar([i + (j - (len(groups) - 1) / 2) * (w + 0.02) for i, _ in pts],
               [value(grid[(x, g)], mem, key) for _, x in pts], width=w, color=colors[g],
               label=str(g), zorder=2)
    ax.set_xticks(range(len(xs)), [str(x) for x in xs])


def main(out):
    plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Arial", "DejaVu Sans"],
                         "font.size": 8, "axes.labelsize": 7, "xtick.labelsize": 6,
                         "ytick.labelsize": 6, "legend.fontsize": 6,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "axes.linewidth": 0.6, "pdf.fonttype": 42})
    rows, mem = load()
    sc_rows = sorted((r for n, r in rows.items() if n.startswith("s_") and n in mem),
                     key=lambda r: int(r["nonlinear"]))
    sc = {(int(r["nFields"]), int(r["nConditions"])): r for r in sc_rows}
    ts = {(int(r["k"]), int(r["nAgg"])): r for n, r in rows.items() if n.startswith("t_")}
    ks = sorted({k for k, _ in ts})

    if LAYOUT == "1col":
        fig, grid = plt.subplots(2, 3, figsize=(3.5, 2.45 if PROFILE == "sorted" else 2.3))
        fig.subplots_adjust(left=0.10, right=0.995, top=0.98, bottom=0.13, wspace=0.75,
                            hspace=1.15 if PROFILE == "sorted" else 0.85)
        top, bot = list(grid[0]), list(grid[1])
    else:
        fig, flat = plt.subplots(1, 6, figsize=(7.16, 1.4))
        fig.subplots_adjust(left=0.045, right=0.995, top=0.97, bottom=0.33, wspace=0.70)
        top, bot = list(flat[:3]), list(flat[3:])

    for col, (key, yl) in enumerate(METRICS):
        a, b = top[col], bot[col]
        if PROFILE == "sorted":
            a.bar(range(len(sc_rows)), [value(r, mem, key) for r in sc_rows], width=0.7, color=SLATE,
                  zorder=2)
            keep = {"10/0", "26/5", "100/10", "150/20", "200/50"} if LAYOUT == "2col" \
                else {"10/0", "26/5", "100/10", "200/50"}
            ticks = [(i, f"{r['nFields']}/{r['nConditions']}") for i, r in enumerate(sc_rows)]
            ticks = [(i, t) for i, t in ticks if t in keep]
            a.set_xticks([i for i, _ in ticks], [t for _, t in ticks], rotation=45, ha="right",
                         rotation_mode="anchor", fontsize=5.5)
            a.set_xlabel("Fields / conditions", labelpad=1)
        else:
            grouped(a, sc, [50, 100, 150, 200], [10, 20, 30], SLATES, mem, key, 0.27)
            a.set_xlabel("Fields", labelpad=1)
        grouped(b, ts, ks, [1, 2, 4], TEAL, mem, key, 0.27)
        b.set_xlabel("Samples per window", labelpad=1)
        for ax in (a, b):
            ax.set_ylabel(yl)
            ax.grid(axis="y", lw=0.4, color="#dddddd", zorder=0)
            ax.tick_params(axis="x", length=0)

    for ax in bot:
        ax.tick_params(axis="x", labelsize=5)
    leg = dict(ncol=4, frameon=False, handlelength=0.9, handletextpad=0.3, columnspacing=0.7,
               borderaxespad=0, handleheight=0.7, fontsize=6)

    def legend(ax, title):
        ax.set_ylim(top=ax.get_ylim()[1] * 1.45)
        ax.legend(title=title, ncol=3, frameon=False, loc="upper left", handlelength=0.9,
                  handletextpad=0.3, columnspacing=0.6, borderaxespad=0.1, handleheight=0.7,
                  fontsize=5.5, title_fontsize=5.5, alignment="left")

    legend(bot[0], "Aggregate conditions")
    if PROFILE == "grouped":
        legend(top[0], "Conditions")
    names = ["Profile, time", "Profile, constraints", "Profile, memory",
             "Sensor, time", "Sensor, constraints", "Sensor, memory"]
    for i, ax in enumerate(top + bot):
        y = -0.70 if (i < 3 and PROFILE == "sorted") else -0.42
        ax.text(0.5, y, f"({'abcdef'[i]}) {names[i]}", transform=ax.transAxes, ha="center", va="top",
                fontsize=7)
    fig.savefig(out, bbox_inches="tight", pad_inches=0.02)
    fig.savefig(out.replace(".pdf", ".png"), dpi=220, bbox_inches="tight", pad_inches=0.02)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "fig_scaling.pdf")
