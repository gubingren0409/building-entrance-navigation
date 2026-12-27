"""Export binding-call and loopback latency comparisons from the paired results."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties


def plot(summary, output):
    report = json.loads(summary.read_bytes())
    arms = ("existing", "request_bindings")
    count_fields = ("native_bind_calls", "surveyed_bind_calls")
    latency_fields = ("request_p50_ms", "request_p95_ms", "request_p99_ms")
    calls = {arm: [sum(row[field] for row in report["binding_calls_without_timer"] if row["arm"] == arm)
                   for field in count_fields] for arm in arms}
    http = {row["arm"]: row for row in report["summary"] if row["mode"] == "loopback_http"}
    latency = {arm: [http[arm][field] for field in latency_fields] for arm in arms}
    font_file = Path("C:/Windows/Fonts/msyh.ttc")
    chinese = font_file.is_file()
    font = FontProperties(fname=str(font_file)) if chinese else FontProperties()
    labels = ("原导航服务", "单次请求内复用") if chinese else ("Existing service", "Binding reuse within request")
    names = ("街道路网", "校园路网") if chinese else ("Street graph", "Campus graph")
    titles = ("位置匹配调用次数", "本机 HTTP 导航请求耗时") if chinese else (
        "Map matching calls", "Loopback HTTP navigation latency")
    plt.rcParams.update({"pdf.fonttype": 42, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.labelcolor": "#26382e", "text.color": "#26382e"})
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 4.05), layout="constrained")
    for ax, values, ticks, label_unit, fmt, title in zip(
            axes, (calls, latency), (names, ("P50", "P95", "P99")),
            ("累计次数" if chinese else "Total calls", "毫秒" if chinese else "Milliseconds"),
            ("%d", "%.2f"), titles):
        for index, arm in enumerate(arms):
            bars = ax.bar([k + (-0.18 if index == 0 else 0.18) for k in range(len(ticks))],
                          values[arm], width=0.34, label=labels[index],
                          color=("#376657", "#dfaf8a")[index], hatch=("", "//")[index],
                          edgecolor="#283b31")
            ax.bar_label(bars, fmt=fmt, fontsize=10, padding=2)
        ax.set_xticks(range(len(ticks)), ticks, fontproperties=font)
        ax.set_ylim(0, max(max(sequence) for sequence in values.values()) * 1.30)
        ax.set_title(title, fontproperties=font, loc="left", fontsize=13)
        ax.set_ylabel(label_unit, fontproperties=font)
        ax.grid(axis="y", alpha=0.16)
        ax.legend(frameon=False, prop=font, loc="upper right")
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output.with_suffix(".png"), dpi=260)
    fig.savefig(output.with_suffix(".pdf"))
    output.with_name(output.name + "_data.json").write_text(json.dumps({
        "source": summary.name, "binding_count_fields": count_fields, "binding_counts": calls,
        "http_request_latency_fields": latency_fields, "http_request_latency_ms": latency,
        "latency_calls_per_arm": {arm: http[arm]["n"] for arm in arms},
        "notes": "Bind counts are an instrumented pass. HTTP percentiles exclude official notice ingestion.",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    plot(args.summary, args.output)
