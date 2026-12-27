"""Compare matched timing replays and separate official-network spot checks."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt


PAPER = "#f7f6ee"
INK = "#203b33"
FIRST = "#34776c"
FULL = "#bc7e39"
LABELS = {"sequential_5": "5 workers · sequential", "overlap_5": "5 workers · overlap", "overlap_7": "7 workers · overlap"}


def compare(ax, rows, unit, heading):
    ax.set_facecolor(PAPER)
    ax.set_title(heading, loc="left", fontsize=12, color=INK, pad=11, weight="semibold")
    for index, (label, first, full) in enumerate(rows):
        for y, value, color in ((index - .17, first, FIRST), (index + .17, full, FULL)):
            if value is not None:
                ax.barh(y, value, height=.25, color=color, zorder=2)
                ax.annotate(f"{value:.{3 if unit == 'replay seconds' else 2}f}", (value, y), xytext=(3, 0),
                            textcoords="offset points", va="center", fontsize=8.5, color=INK, zorder=3)
    right = max(value for row in rows for value in row[1:] if value is not None)
    ax.set_xlim(0, right * 1.22)
    ax.set_yticks(range(len(rows)), [row[0] for row in rows], color=INK, fontsize=8.4)
    ax.invert_yaxis()
    ax.set_xlabel(unit, color="#50665e", fontsize=9)
    ax.tick_params(length=0, labelcolor="#50665e")
    ax.grid(axis="x", color="#d7ded2", lw=.65, zorder=1)
    ax.spines[:].set_visible(False)


def draw(data, output):
    doc = json.loads(data.read_bytes())
    replays = [(LABELS[mode], timings["first_route_s"]["p50_s"], timings["full_refresh_s"]["p50_s"])
               for mode, timings in doc["summary"].items()]
    actual = [(LABELS[r["mode"]], r["first_route_s"], r["full_refresh_s"]) for r in doc["live"]]
    fig, axes = plt.subplots(1, 2, figsize=(10.7, 4.65), gridspec_kw={"width_ratios": [1.15, 1]})
    fig.patch.set_facecolor(PAPER)
    fig.subplots_adjust(left=.19, right=.97, top=.72, bottom=.27, wspace=.60)
    fig.text(.058, .915, "When the walking app can start routing", color=INK, fontsize=19, weight="bold")
    fig.text(.058, .84, "Harvard Yard · fixed-source checks and notice discovery", color="#50665e", fontsize=11)
    compare(axes[0], replays, "replay seconds", "Matched response replay · P50")
    compare(axes[1], actual, "wall-clock seconds", "Official-network spot checks")
    handles = [plt.Rectangle((0, 0), 1, 1, color=FIRST, label="First eligible route"),
               plt.Rectangle((0, 0), 1, 1, color=FULL, label="Complete source refresh")]
    fig.legend(handles=handles, ncol=2, loc="lower left", bbox_to_anchor=(.05, .117), frameon=False,
               labelcolor=INK, fontsize=9, columnspacing=2.5)
    fig.text(.058, .063, "Nine replays per setting at 2.5% of the captured delays. One live observation per displayed setting.",
             fontsize=8.5, color="#50665e")
    for suffix in ("png", "pdf"):
        fig.savefig(output.with_suffix(f".{suffix}"), facecolor=PAPER, dpi=210)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    draw(args.data, args.output)
