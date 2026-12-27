"""Draw strict results for the open development and independent confirmation sets."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from harvard_bound_restrictions_trial import METHODS


def draw(open_results, confirmation, output):
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "Noto Sans CJK SC", "DejaVu Sans"]
    names = ["第十三批基线", "仅范围", "仅例外", "范围与例外"]
    palette = ["#8599ac", "#5c87b5", "#438bb0", "#087d74"]
    fig, panels = plt.subplots(1, 2, figsize=(10, 4.6), facecolor="#f8fafc")
    for ax, path, purpose in zip(panels, (open_results, confirmation), ("已见开发复跑", "新封存确认"), strict=True):
        values = json.loads(path.read_bytes())["exact"]["summary"]
        rows = [values[method] for method in METHODS]
        denominator = rows[0]["strict_eligible"]
        assert all(row["strict_eligible"] == denominator for row in rows)
        scores = [row["strict_matches"] for row in rows]
        ax.set_facecolor("#f8fafc")
        bars = ax.bar(names, scores, color=palette, width=.60, zorder=2)
        for bar, number in zip(bars, scores, strict=True):
            ax.text(bar.get_x() + bar.get_width() / 2, number + .19, f"{number}/{denominator}",
                    ha="center", color="#253c52", weight="bold", fontsize=11)
        ax.set_ylim(0, denominator + .7)
        ax.set_title(f"{purpose} · {rows[0]['documents']} 份公告", loc="left", fontsize=12, color="#253c52", pad=12)
        ax.set_yticks(range(0, denominator + 1, 3))
        ax.set_axisbelow(True)
        ax.yaxis.grid(color="#d8e2eb", lw=.7)
        ax.tick_params(length=0, labelsize=9, colors="#3b566d")
        for side in ax.spines.values():
            side.set_visible(False)
    panels[0].set_ylabel("严格声明匹配数", color="#3b566d", labelpad=9)
    fig.text(.085, .917, "道路范围与沿线住户例外", fontsize=17, weight="bold", color="#162f43")
    fig.text(.085, .055, "每份公告只抽取一次，四组共用输出。两批数据分别计分。", color="#455d70", size=9)
    fig.subplots_adjust(left=.09, bottom=.19, right=.97, top=.80, wspace=.25)
    output.mkdir(parents=True, exist_ok=True)
    for extension in ("png", "pdf"):
        fig.savefig(output / f"scope_binding_confirmation.{extension}", dpi=250, facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("opened_scores", "confirmation_scores", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    draw(args.opened_scores, args.confirmation_scores, args.output)
