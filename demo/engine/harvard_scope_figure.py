"""Render held-out object, strict and by-method precision counts."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

from harvard_indexed_trial import METHOD
from harvard_scope_evidence_trial import POLICIES


def draw(scores, output):
    totals = scores["exact"]["summary"]
    methods = (METHOD, *POLICIES.values())
    font_path = Path("C:/Windows/Fonts/msyh.ttc")
    chinese = font_path.is_file()
    font = FontProperties(fname=font_path) if chinese else FontProperties()
    labels = ("原编号证据", "空间字词", "谓语绑定", "绑定与有限回指") if chinese else (
        "Indexed baseline", "Spatial words", "Predicate", "Predicate + reference")
    panels = [("对象精确匹配", "Exact object matching", "object_matches", "targets"),
              ("严格字段通过", "Strict field matching", "strict_matches", "strict_eligible")]
    bg, ink = "#f6f9f7", "#193531"
    colors = ["#849795", "#88b8b2", "#3a8981", "#185c55"]
    fig, axes = plt.subplots(1, 2, figsize=(9.8, 3.75), sharey=True, facecolor=bg)
    positions = list(range(len(methods)))
    for ax, (cn_title, en_title, numerator, denominator) in zip(axes, panels, strict=True):
        top = max(totals[arm][denominator] for arm in methods)
        data = [totals[arm][numerator] for arm in methods]
        ax.hlines(positions, 0, top, color="#dce7e2", lw=2)
        ax.barh(positions, data, color=colors, height=.32)
        ax.scatter(data, positions, c=colors, s=27, zorder=3, clip_on=False)
        for y, (arm, value) in enumerate(zip(methods, data, strict=True)):
            ax.text(top + .12, y, f"{value}/{totals[arm][denominator]}", va="center", color=ink, fontsize=11)
        ax.set_facecolor(bg)
        ax.set_xlim(0, top * 1.25)
        ax.set_xticks([0, top])
        ax.tick_params(axis="x", labelsize=8, colors="#657a72")
        ax.set_title(cn_title if chinese else en_title, loc="left", color=ink, fontsize=13,
                     fontproperties=font, pad=10)
        ax.set_yticks(positions, labels, fontproperties=font, color=ink)
        ax.tick_params(length=0, pad=8)
        for spine in ax.spines.values():
            spine.set_visible(False)
    axes[0].invert_yaxis()
    heading = "第七批公告 · 空间对象独立盲测" if chinese else "Held-out notices · Spatial objects"
    footer = "同一批公告与模型输出。每种方法均离线评分。" if chinese else (
        "All methods share the notices and model outputs. Scoring takes place offline.")
    fig.text(.18, .91, heading, color=ink, fontproperties=font, fontsize=16, weight="bold")
    fig.text(.18, .09, footer, color="#53665f", fontproperties=font, fontsize=10)
    fig.subplots_adjust(left=.18, right=.96, bottom=.19, top=.76, wspace=.13)
    for suffix in ("png", "pdf"):
        fig.savefig(output / f"seventh_scope_confirmation.{suffix}", dpi=240)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scores", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    draw(json.loads(args.scores.read_bytes()), args.output)
