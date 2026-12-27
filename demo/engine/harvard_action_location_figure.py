"""Render paired recovered and unmatched objects on the blind notice batch."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

from harvard_action_location_trial import METHODS


def draw(scores, output):
    rows = [scores["exact"]["summary"][name] for name in METHODS.values()]
    local_font = Path("C:/Windows/Fonts/msyh.ttc")
    cn = local_font.is_file()
    font = FontProperties(fname=local_font) if cn else FontProperties()
    labels = ("原方法", "最近位置", "动作约束") if cn else ("Previous method", "Nearest mention", "Action-bound mention")
    headings = ("匹配参考对象", "未匹配的输出", "严格字段通过") if cn else (
        "Exact object matches", "Unmatched predictions", "Strict field matches")
    bg, fg = "#f6f9f7", "#204139"
    fig, axes = plt.subplots(1, 3, figsize=(11.1, 3.55), facecolor=bg, sharey=True)
    panels = [([r["object_matches"] for r in rows], [r["targets"] for r in rows]),
              ([r["unmatched_predictions"] for r in rows], [r["predictions"] for r in rows]),
              ([r["strict_matches"] for r in rows], [r["strict_eligible"] for r in rows])]
    palette = ["#92aaa4", "#c58761", "#357c71"]
    for ax, title, (values, counts) in zip(axes, headings, panels, strict=True):
        max_count = max(counts)
        ax.hlines(range(3), 0, max_count, color="#dce8e1", lw=2)
        ax.barh(range(3), values, color=palette, height=.32)
        ax.scatter(values, range(3), c=palette, s=25, zorder=4, clip_on=False)
        for y, (value, count) in enumerate(zip(values, counts, strict=True)):
            ax.text(max_count + .15, y, f"{value}/{count}", va="center", color=fg, fontsize=11)
        ax.set_facecolor(bg)
        ax.set_xlim(0, max_count * 1.28)
        ax.set_xticks([])
        ax.set_title(title, loc="left", color=fg, fontsize=12, fontproperties=font)
        ax.set_yticks(range(3), labels, fontproperties=font, color=fg)
        ax.tick_params(length=0, pad=8)
        for spine in ax.spines.values():
            spine.set_visible(False)
    axes[0].invert_yaxis()
    title = "第八批公告 · 重复地名的定位与拒判" if cn else "Held-out notices · Repeated place mentions"
    footer = "5 份官方公告。同一批原文、模型和参考标注。" if cn else "Five official notices shared across three methods."
    fig.text(.15, .91, title, fontsize=15.5, color=fg, fontproperties=font)
    fig.text(.15, .07, footer, fontsize=9.5, color="#5d7067", fontproperties=font)
    fig.subplots_adjust(left=.15, right=.97, bottom=.18, top=.76, wspace=.13)
    for suffix in ("png", "pdf"):
        fig.savefig(output / f"eighth_action_location_confirmation.{suffix}", dpi=240)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scores", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    draw(json.loads(args.scores.read_bytes()), args.output)
