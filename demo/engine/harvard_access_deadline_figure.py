"""Render the two observed active-browser access-window rechecks."""
import argparse
from datetime import datetime
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties


def draw(folder, output, font_path):
    font = FontProperties(fname=font_path)
    evidence = [json.loads((folder / f"{case}_expiration.json").read_bytes()) for case in ("gate", "library")]
    bg, ink = "#f4f7f4", "#163a30"
    fig, ax = plt.subplots(figsize=(10.3, 3.8), facecolor=bg)
    ax.set_facecolor(bg)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.tick_params(length=0)
    ax.set(xlim=(-530, 31), ylim=(-.53, 1.45))
    ax.set_yticks([1, 0], ["Morgan Gate", "Widener Library"], fontproperties=font, color=ink)
    ax.set_xticks([-480, -360, -240, -120, 0], ["−8", "−6", "−4", "−2", "0"], color=ink)
    ax.set_xlabel("距窗口正式结束的分钟数", color=ink, fontproperties=font, labelpad=7)
    ax.vlines(0, -.23, 1.3, color="#ad7155", linestyle="--", linewidth=1.15)
    for level, row in zip((1, 0), evidence, strict=True):
        window = datetime.fromisoformat(row["window_end"])
        departure = datetime.fromisoformat(row["before"]["source_status"]["evaluated_at"])
        first = (departure - window).total_seconds()
        stop = -row["seconds_before_window_end"]
        ax.hlines(level, first, stop, linewidth=6, color="#559789")
        ax.hlines(level, stop, 0, linewidth=6, color="#d9b6a2")
        ax.scatter([first, stop], [level, level], s=[37, 58], color=["#559789", "#ad7155"], zorder=4)
        minutes = int(-stop // 60)
        seconds = round(-stop % 60, 1)
        ax.text(stop, level + .14, f"提前 {minutes} 分 {seconds:.1f} 秒撤回", ha="center", va="bottom",
                color=ink, fontproperties=font, fontsize=11)
        ax.text(first, level - .18, f"{row['before']['distance_m']:.2f} 米", ha="left", va="top", color="#4c695f",
                fontproperties=font, fontsize=10.5)
    fig.text(.175, .91, "预计到达时限触发路线复核", color=ink, fontsize=17, fontproperties=font)
    fig.text(.175, .075, "真实步行地图和浏览器 · 院门用已核查的冬休政策 · 馆舍营业时段受控", color="#4e6961",
             fontsize=9.5, fontproperties=font)
    fig.subplots_adjust(left=.175, right=.97, bottom=.234, top=.77)
    for suffix in ("png", "pdf"):
        fig.savefig(output / f"yard_library_deadlines.{suffix}", dpi=240, facecolor=bg)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--font", type=Path, default=Path("C:/Windows/Fonts/msyh.ttc"))
    args = parser.parse_args()
    draw(args.evidence, args.output, args.font)
