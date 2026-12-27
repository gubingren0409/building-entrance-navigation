"""Render exact calendar endpoint and full-field accuracy from one frozen batch."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

from harvard_calendar_context_trial import BASELINE, METHODS


def draw(data, output):
    path = Path("C:/Windows/Fonts/msyh.ttc")
    font = FontProperties(fname=path) if path.is_file() else FontProperties()
    chinese = path.is_file()
    text = ("原版索引", "共同帧 · 原时标", "共同帧 · 公文年份", "共同帧 · 受证日期") if chinese else (
        "Original index", "Shared frames · legacy dates", "Shared frames · document year", "Shared frames · verified dates")
    arms = [BASELINE, *METHODS.values()]
    colors = ["#93a7a0", "#8da6b0", "#c88866", "#328477"]
    values = [[data["endpoints"][arm][key] for arm in arms] for key in ("correct", "known")]
    strict = [[data["exact"]["summary"][arm][key] for arm in arms] for key in ("strict_matches", "strict_eligible")]
    bg = "#f4f8f5"
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4), facecolor=bg, sharey=True)
    names = ("已知起止端点正确", "严格字段完整通过") if chinese else ("Known time endpoints correct", "Full-field exact matches")
    for ax, (num, den), title in zip(axes, (values, strict), names, strict=True):
        top = max(den)
        ax.set_facecolor(bg)
        ax.hlines(range(4), 0, top, color="#dce8e2", lw=2)
        ax.barh(range(4), num, color=colors, height=.36)
        ax.scatter(num, range(4), c=colors, zorder=4, s=28, clip_on=False)
        for index, (amount, count) in enumerate(zip(num, den, strict=True)):
            ax.text(top + .16, index, f"{amount}/{count}", va="center", fontsize=11, color="#173c33")
        ax.set_xlim(0, top * 1.24)
        ax.set_xticks([])
        ax.set_yticks(range(4), text, fontproperties=font, color="#294b41")
        ax.tick_params(length=0, pad=9)
        ax.set_title(title, loc="left", fontsize=13, fontproperties=font, color="#173c33", pad=10)
        for spine in ax.spines.values():
            spine.set_visible(False)
    axes[0].invert_yaxis()
    title = "第九批公告 · 年份来源与日期归属" if chinese else "Held-out notices · Calendar context"
    footer = "共帧三组使用同一份补证模型输出。原版索引单独调用同配置模型。" if chinese else (
        "Three methods share enriched frames. The original index uses a separate model call with the same configuration.")
    fig.text(.2, .9, title, fontproperties=font, fontsize=17, color="#173c33")
    fig.text(.2, .08, footer, fontproperties=font, fontsize=9.4, color="#557269")
    fig.subplots_adjust(left=.2, right=.97, bottom=.18, top=.76, wspace=.14)
    for suffix in ("png", "pdf"):
        fig.savefig(output / f"ninth_calendar_context.{suffix}", dpi=240, facecolor=bg)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scores", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    draw(json.loads(args.scores.read_bytes()), args.output)
