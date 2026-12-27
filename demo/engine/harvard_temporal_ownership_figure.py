"""Plot development counterexamples and blind matches on their own denominators."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

from harvard_indexed_trial import METHOD
from harvard_temporal_ownership_trial import CONFLICTS, EXPLICIT


def draw(mutations, scores, output):
    methods = (METHOD, CONFLICTS, EXPLICIT)
    local_font = Path("C:/Windows/Fonts/msyh.ttc")
    chinese = local_font.is_file()
    font = FontProperties(fname=local_font) if chinese else FontProperties()
    names = ("编号证据", "冲突门控", "显式归属") if chinese else ("Indexed", "Conflict gate", "Explicit proof")
    headings = ("已见反例保留的错绑", "独立盲测严格命中") if chinese else (
        "Wrong assignments retained", "Strict matches on unseen notices")
    footer = ("左图使用已见公告中的人工错绑。右图使用独立标注与同一批真实模型输出。"
              if chinese else
              "Left: deliberate mutations of known notices. Right: independent blind labels and shared model output.")
    totals = scores["exact"]["summary"]
    wrong = [sum(row["retains_all_wrong_token_ids"] for row in mutations["cases"] if row["method"] == arm)
             for arm in methods]
    sizes = (sum(row["method"] == METHOD for row in mutations["cases"]), totals[METHOD]["strict_eligible"])
    strict = [totals[arm]["strict_matches"] for arm in methods]
    fig, axes = plt.subplots(1, 2, figsize=(8.2, 3.8), facecolor="#f7f8f4")
    colors = ("#73918b", "#13757c", "#b67a43")
    for ax, data, ceiling, title in zip(axes, (wrong, strict), sizes, headings):
        ax.set_facecolor("#f7f8f4")
        ax.bar(range(3), data, color=colors, width=.52, zorder=3)
        for x, value in enumerate(data):
            ax.text(x, value + .10, f"{value}/{ceiling}", ha="center", color="#253e38", fontsize=11,
                    fontproperties=font)
        ax.set_title(title, loc="left", color="#233c36", fontsize=12, fontproperties=font, pad=10)
        ax.set_xticks(range(3), names, fontproperties=font)
        ax.set(ylim=(0, max(1, ceiling) + .58), xlim=(-.58, 2.58))
        ax.set_yticks(range(ceiling + 1))
        ax.grid(axis="y", color="#e0e6df", linewidth=.8, zorder=0)
        ax.tick_params(length=0, labelcolor="#455a54")
        for spine in ("top", "left", "right"):
            ax.spines[spine].set_visible(False)
        ax.spines["bottom"].set_color("#becbc4")
    fig.text(.065, .055, footer, color="#526763", fontsize=8, fontproperties=font)
    fig.subplots_adjust(left=.075, right=.97, bottom=.24, top=.80, wspace=.27)
    output.mkdir(parents=True, exist_ok=True)
    for suffix in ("png", "pdf"):
        fig.savefig(output / f"temporal_ownership_check.{suffix}", dpi=260, facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("development_mutations", type=Path)
    parser.add_argument("blind_scores", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    draw(json.loads(args.development_mutations.read_bytes()), json.loads(args.blind_scores.read_bytes()), args.output)
