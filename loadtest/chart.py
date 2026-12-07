"""Chart two load-test runs side by side: throughput and p95 latency per user count.

    python loadtest/chart.py <out.png> <label>=<stats_history.csv> [<label>=<csv> ...]

e.g. python loadtest/chart.py docs/images/09-load-test.png \
        "1 worker=loadtest/results/aws-1worker_stats_history.csv" \
        "2 workers=loadtest/results/aws-2workers_stats_history.csv"

Needs matplotlib.
"""

import sys

import matplotlib.pyplot as plt

from summarize import stages

COLORS = ["#257de0", "#f47230", "#00b894"]  # categorical slots, fixed order
INK, INK_2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"


def main(out: str, runs: list[str]) -> None:
    series = []
    for arg in runs:
        label, path = arg.split("=", 1)
        series.append((label, stages(path)))

    plt.rcParams.update({"font.size": 10, "text.color": INK, "axes.labelcolor": INK_2,
                         "xtick.color": INK_2, "ytick.color": INK_2})
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.8), dpi=150)
    panels = [("rps", "Throughput (requests/s)", 1), ("p95", "p95 response time (s)", 1000)]
    for ax, (key, title, scale) in zip(axes, panels):
        for color, (label, st) in zip(COLORS, series):
            xs = [s["users"] for s in st]
            ys = [s[key] / scale for s in st]
            ax.plot(xs, ys, color=color, linewidth=2, marker="o", markersize=6,
                    markeredgecolor="white", markeredgewidth=1.5, label=label)
            ax.annotate(label, (xs[-1], ys[-1]), xytext=(6, 0), textcoords="offset points",
                        va="center", color=INK, fontsize=9)
        ax.set_title(title, loc="left", color=INK, fontsize=11)
        ax.set_xlabel("Simulated users")
        ax.set_xticks([s["users"] for s in series[0][1]])
        ax.set_ylim(bottom=0)
        ax.set_xlim(0, max(s["users"] for _, st in series for s in st) * 1.18)
        ax.grid(axis="y", color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(AXIS)
        ax.tick_params(length=0)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, frameon=False, loc="upper left", ncol=len(series), labelcolor=INK_2)
    fig.tight_layout(rect=(0, 0, 1, 0.92))
    fig.savefig(out, facecolor="white")
    print(f"Saved {out}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
