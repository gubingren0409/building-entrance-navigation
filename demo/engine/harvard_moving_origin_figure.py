"""Plot measured planning and service latency from the moving-origin trial."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties


def render(summary_file, output):
    report = json.loads(summary_file.read_bytes())
    rows = {(row["level"], row["sequence"], row["arm"]): row for row in report["summary"]}
    levels = (("harvard_jfk_osm", "Harvard + JFK"), ("municipal_campus_scale", "市政校园范围图"))
    names = (("on_route", "沿原路线"), ("mixed_updates", "混合更新"), ("off_route", "偏离原路线"))
    font_path = Path("C:/Windows/Fonts/msyh.ttc")
    font = FontProperties(fname=str(font_path)) if font_path.exists() else FontProperties(family="sans-serif")
    if not font_path.exists():
        levels = (("harvard_jfk_osm", "Harvard + JFK"), ("municipal_campus_scale", "Municipal campus graph"))
        names = (("on_route", "On route"), ("mixed_updates", "Mixed"), ("off_route", "Off route"))
    chinese = font_path.exists()
    plt.rcParams.update({"pdf.fonttype": 42, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.labelcolor": "#243429", "text.color": "#243429"})
    fig, (search, service) = plt.subplots(1, 2, figsize=(11.4, 4.15), gridspec_kw={"width_ratios": [1.3, 1]},
                                         layout="constrained")
    x, categories = [], []
    chart_data = []
    for graph_key, graph_name in levels:
        for sequence, title in names:
            base = rows.get((graph_key, sequence, "same_origin_astar"))
            if base is None:
                continue
            candidate = rows[(graph_key, sequence, "moving_origin_astar")]
            idx = len(categories)
            categories.append(f"{graph_name}\n{title}")
            for offset, metric, shape, color, label in (
                (-0.14, "p50_ms", "o", "#256353", "P50"), (0.14, "p95_ms", "D", "#944f2b", "P95"),
            ):
                ratio = candidate[metric] / base[metric]
                x.append(ratio)
                search.plot(idx + offset, ratio, shape, color=color, markersize=7, label=label if idx == 0 else None)
                chart_data.append({"panel": "native", "graph": graph_key, "sequence": sequence,
                                   "metric": metric, "current": base[metric], "candidate": candidate[metric],
                                   "ratio": ratio, "calls_per_arm": base["n"]})
    search.axhline(1, linestyle="--", linewidth=1.2, color="#606c61")
    search.set_xticks(range(len(categories)), categories, fontproperties=font, fontsize=7.5)
    search.set_ylabel("候选耗时 / 同起点复用 A*" if chinese else "Candidate latency / same-origin A*", fontproperties=font)
    search.set_title("街道路网搜索" if chinese else "Street graph search", loc="left", fontproperties=font, fontsize=13)
    search.set_ylim(0, max(1.12, max(x) + 0.07))
    search.legend(frameon=False, ncols=2, fontsize=9, loc="lower left")
    search.grid(axis="y", alpha=0.16)

    baseline = rows[("navigation_service", "official_notice_replay", "existing")]
    candidate = rows[("navigation_service", "official_notice_replay", "moving_origin")]
    for delta, row, color, hatch, label in (
        (-0.18, baseline, "#386957", "", "现有导航服务" if chinese else "Existing service"),
        (0.18, candidate, "#dba683", "//", "启用后缀复用" if chinese else "With suffix reuse"),
    ):
        metric_names = ("p50_ms", "p95_ms", "p99_ms")
        values = [row[key] for key in metric_names]
        bars = service.bar([i + delta for i in range(3)], values, width=0.34,
                           color=color, edgecolor="#33473d", hatch=hatch, label=label)
        service.bar_label(bars, fmt="%.2f", padding=2, fontsize=8)
        chart_data.append({"panel": "service", "arm": row["arm"], "calls": row["n"],
                           **{key: row[key] for key in metric_names}})
    service.set_xticks(range(3), ("P50", "P95", "P99"))
    service.set_ylim(0, max(candidate["p99_ms"], baseline["p99_ms"]) * 1.24)
    service.set_ylabel("服务计算与结果编码 / 毫秒" if chinese else "Service and response encoding / ms", fontproperties=font)
    service.set_title("完整导航服务" if chinese else "Navigation service", loc="left", fontproperties=font, fontsize=13)
    service.legend(frameon=False, prop=font, loc="upper left")
    service.grid(axis="y", alpha=0.16)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output.with_suffix(".png"), dpi=260)
    fig.savefig(output.with_suffix(".pdf"))
    output.with_name(output.name + "_data.json").write_text(json.dumps(
        {"source": summary_file.name, "matplotlib": matplotlib.__version__,
         "meaning": "Point ratios use matching percentile estimates; neither panel is a confidence interval.",
         "data": chart_data}, ensure_ascii=False, indent=2), encoding="utf-8")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("output", type=Path)
    arguments = parser.parse_args()
    render(arguments.summary, arguments.output)
