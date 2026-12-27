"""Show the observed one-off and periodic reopening evidence as a study illustration."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.patches import FancyBboxPatch


def render(first_score, review_score, output):
    main = json.loads(first_score.read_bytes())["metrics"]["bound_access_subject"]
    dev = json.loads(review_score.read_bytes())["metrics"]["recurrence_aware"]
    if main["kind"]["tp"] != 1 or main["kind"]["fp"] != 1 or dev["kind"]["fp"] != 0:
        raise ValueError("The figure describes the first confirmation and its specific post-reveal replay")
    face = Path("C:/Windows/Fonts/msyh.ttc")
    chinese = face.is_file()
    font = FontProperties(fname=str(face)) if chinese else FontProperties()
    labels = (
        ("Cambridge 市政历史公告", "地下通道已向行人与骑行者恢复。", "单次恢复声明", "来源报告已发生"),
        ("Cambridge 施工许可规则", "工作日白天限制，收工时恢复。", "周期安排", "工作日结束是重复条件"),
    ) if chinese else (
        ("Historical municipal bulletin", "Underpass reopened for walking and cycling.", "One-off reopening", "Reported by the issuer"),
        ("Construction permit policy", "Restricted by day and reopened after work.", "Recurring schedule", "End of a repeated window"),
    )
    title = "同样写到恢复，事件性质不同" if chinese else "Reopening language can describe different events"
    condition = ("现场路况审批需匹配来源、位置、方式与有效时段。"
                 if chinese else "Routing updates require verified ownership, location, mode and time.")
    qualifier = ("历史正例与本批已见误报的对照" if chinese
                 else "Historical positive and the reviewed false-positive example")
    fig, ax = plt.subplots(figsize=(10.2, 3.65), layout="constrained")
    plt.rcParams["pdf.fonttype"] = 42
    ax.set(xlim=(0, 1), ylim=(0, 1))
    ax.axis("off")
    ink = "#21392d"
    ax.text(0.025, 0.94, title, fontproperties=font, fontsize=20, color=ink, va="center")
    ax.text(0.025, 0.82, qualifier, fontproperties=font, fontsize=10, color="#425549", va="center")
    for row, (source, details, outcome, basis) in enumerate(labels):
        y = 0.52 - 0.25 * row
        code = "#356452" if row == 0 else "#a76345"
        for x, w, color in ((0.025, 0.46, "#eef2ec"), (0.565, 0.41, "#f4efe5" if row else "#e7f0e8")):
            ax.add_patch(FancyBboxPatch((x, y), w, 0.17, boxstyle="round,pad=0.012,rounding_size=0.012",
                                        facecolor=color, edgecolor="#c7d2c6", linewidth=0.9))
        ax.text(0.045, y + 0.12, source, fontproperties=font, fontsize=11, color=ink, va="center")
        ax.text(0.045, y + 0.052, details, fontproperties=font, fontsize=10.2, color="#405347", va="center")
        ax.annotate("", xy=(0.553, y + 0.085), xytext=(0.496, y + 0.085),
                    arrowprops={"arrowstyle": "-|>", "lw": 1.65, "color": code})
        ax.text(0.587, y + 0.12, outcome, fontproperties=font, fontsize=13, color=code, va="center")
        ax.text(0.587, y + 0.052, basis, fontproperties=font, fontsize=10.2, color="#405347", va="center")
    ax.text(0.025, 0.09, condition, fontproperties=font, fontsize=10, color="#425549", va="center")
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output.with_suffix(".png"), dpi=280)
    fig.savefig(output.with_suffix(".pdf"))
    output.with_name(output.name + "_data.json").write_text(json.dumps({
        "case_ids": ["D4A8Q", "S8D7X"], "source": first_score.name, "post_reveal_source": review_score.name,
        "labels": labels, "interpretation": "Paraphrased case comparison, not an unseen recurrence test",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("confirmation", type=Path)
    parser.add_argument("post_reveal", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    render(args.confirmation, args.post_reveal, args.output)
