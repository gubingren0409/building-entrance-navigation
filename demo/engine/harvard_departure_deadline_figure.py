"""Plot the recorded departure cutoff and measured forecast-check costs."""
import argparse
from datetime import datetime
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties


def read(path):
    return json.loads(path.read_bytes())


def draw(receipt, before_index, benchmark, output, font_path):
    font = FontProperties(fname=font_path)
    start = datetime.fromisoformat(receipt["official_closure_start"])
    deadline = datetime.fromisoformat(receipt["departure_cutoff"])
    checked = datetime.fromisoformat(receipt["simulated_check_at"])
    detour = datetime.fromisoformat(receipt["alternate_after_start"]["source_status"]["evaluated_at"])
    cutoff, observed, reroute = [(when - start).total_seconds() for when in (deadline, checked, detour)]
    window = "published_before_route_departure_cutoff"
    old = next(row["timings"] for row in before_index["conditions"] if row["scenario"] == window)
    current = next(row["timings"] for row in benchmark["conditions"] if row["scenario"] == window)
    values = [current["previous"]["p50_ms"], old["deadline"]["p50_ms"], current["deadline"]["p50_ms"]]
    bg, ink, teal, orange = "#f4f7f4", "#193e33", "#378576", "#bc7758"
    fig, (timeline, costs) = plt.subplots(1, 2, figsize=(11.6, 4), facecolor=bg, gridspec_kw={"width_ratios": [1.48, 1]})
    for axis in (timeline, costs):
        axis.set_facecolor(bg)
        for spine in axis.spines.values():
            spine.set_visible(False)
        axis.tick_params(length=0)

    limits = (-90, max(125, reroute + 5))
    timeline.set(xlim=limits, ylim=(0, 1.16), yticks=[])
    timeline.set_xticks([-60, 0, 60, 120], ["−60", "0", "+60", "+120"], color=ink)
    timeline.axhline(.48, color="#cbd8d0", linewidth=4)
    timeline.hlines(.48, limits[0], cutoff, color=teal, linewidth=4)
    timeline.hlines(.48, cutoff, 0, color=orange, linewidth=4)
    timeline.scatter([observed, 0, reroute], [.48] * 3, s=[66, 45, 66], c=[orange, "#ae6850", teal], zorder=3)
    timeline.annotate(f"浏览器撤回旧路线\n提前 {abs(observed):.2f} 秒", xy=(observed, .48), xytext=(-54, .95),
                      fontsize=10.6, ha="center", va="center", fontproperties=font, color=ink,
                      arrowprops={"arrowstyle": "-", "color": orange})
    timeline.annotate("公告关闭生效", xy=(0, .48), xytext=(17, .22), ha="center", va="center",
                      fontsize=10.4, fontproperties=font, color=ink,
                      arrowprops={"arrowstyle": "-", "color": "#ae6850"})
    timeline.annotate("确认替代路线", xy=(reroute, .48), xytext=(97, .9), ha="center", va="center",
                      fontsize=10.4, fontproperties=font, color=ink,
                      arrowprops={"arrowstyle": "-", "color": teal})
    timeline.set_xlabel("相对于公告生效时刻的秒数", fontproperties=font, color=ink, labelpad=9)
    timeline.set_title("浏览器出发复核时间线", loc="left", fontsize=13, fontproperties=font, color=ink, pad=8)

    costs.barh([0, 1, 2], values, color=["#8caaa1", orange, teal], height=.48)
    costs.set_yticks([0, 1, 2], ["旧冲突检查", "新检查 · 未用索引", "新检查 · 复用索引"], color=ink, fontproperties=font)
    costs.invert_yaxis()
    costs.set_xlim(0, max(values) * 1.25)
    costs.set_xticks([])
    for index, value in enumerate(values):
        costs.text(value + .09, index, f"{value:.2f} ms", ha="left", va="center", fontsize=10.5, color=ink)
    costs.set_title("每次空间与时窗检查 P50", loc="left", fontsize=13, fontproperties=font, color=ink, pad=8)

    fig.text(.078, .916, "预计过街时刻与动态路线有效期", fontsize=17, fontproperties=font, color=ink)
    fig.text(.078, .074, "真实历史公告与步行地图 · 受控时钟 · 性能面板基于同一路线的 60 对计时", fontsize=9.5,
             fontproperties=font, color="#527168")
    fig.subplots_adjust(left=.078, right=.963, bottom=.25, top=.76, wspace=.43)
    for extension in ("png", "pdf"):
        fig.savefig(output / f"brattle_departure_deadline.{extension}", dpi=240, facecolor=bg)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--font", type=Path, default=Path("C:/Windows/Fonts/msyh.ttc"))
    args = parser.parse_args()
    draw(read(args.evidence / "departure_deadline.json"), read(args.evidence / "deadline_compute_benchmark_before_index.json"),
         read(args.evidence / "deadline_compute_benchmark.json"), args.output, args.font)
