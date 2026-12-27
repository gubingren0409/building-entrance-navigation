"""Plot the same-door Widener comparison on a common map extent."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection, PolyCollection

from harvard_crosswalk_network import load_reviewed_graph
from harvard_surveyed_approach import SurveyedApproach
from harvard_yard_connector import load_yard_area


def draw(evidence, campus, crosswalk, output):
    results = json.loads(evidence.read_bytes())["cases"]
    normal, detour = (results[name]["result"] for name in ("widener_normal", "widener_one_gate_closed"))
    graph = load_reviewed_graph(crosswalk)
    surveyed = SurveyedApproach(campus, graph)
    yard = load_yard_area()
    routes = (normal["route"], detour["route"])
    xs, ys = zip(*(point for route in routes for point in route))
    west, east, south, north = min(xs) - 26, max(xs) + 36, min(ys) - 19, max(ys) + 22
    buildings, roads, walks = [], [], []
    for way in graph.ways.values():
        tags = way.get("tags", {})
        path = [graph.positions[n] for n in way["nodes"]]
        if tags.get("building") and len(path) >= 4 and path[0] == path[-1]:
            buildings.append(path)
        elif tags.get("highway") in {"primary", "secondary", "tertiary", "residential", "unclassified"}:
            roads.append(path)
        elif tags.get("highway") in {"footway", "pedestrian", "steps", "path"}:
            walks.append(path)

    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "Noto Sans CJK SC", "DejaVu Sans"]
    fig, panels = plt.subplots(1, 2, figsize=(12, 6.2), facecolor="#f7f9fc")
    fig.subplots_adjust(left=.05, bottom=.12, right=.96, top=.81, wspace=.10)
    for ax, result, title, color in zip(panels, (normal, detour),
                                       ("正常规划 · 经 Morgan Gate", "院门封闭 · 经 Solomon Gate"),
                                       ("#235888", "#087d74"), strict=True):
        ax.set_facecolor("#f1f4f6")
        ax.add_collection(PolyCollection([list(yard.exterior.coords)], facecolors="#e2efe5", edgecolors="#bccdc0",
                                         linewidths=.55))
        ax.add_collection(LineCollection(roads, colors="white", linewidths=3.8, zorder=2))
        ax.add_collection(LineCollection(walks, colors="#9caab0", linewidths=.55, alpha=.8, zorder=3))
        ax.add_collection(PolyCollection(buildings, facecolors="#e3ded5", edgecolors="#bbb4a8", linewidths=.55, zorder=4))
        ax.plot(*zip(*result["route"]), color="white", lw=6, zorder=5, solid_joinstyle="round")
        ax.plot(*zip(*result["route"]), color=color, lw=3.15, zorder=6, solid_joinstyle="round")
        for point, label, shift, align in ((result["route"][0], "街道起点", (8, -9), "left"),
                                            (result["route"][-1], "同一目标门外接近点", (8, 9), "left"),
                                            (surveyed.gate_location, "Solomon Gate", (5, -12), "left"),
                                            (surveyed.morgan_location, "Morgan Gate", (-7, 9), "right")):
            ax.scatter(*point, color="#204a63", s=25, edgecolors="white", linewidths=.8, zorder=8)
            ax.annotate(label, point, xytext=shift, textcoords="offset points", ha=align, fontsize=8.5,
                        color="#152d3e", zorder=9, bbox={"boxstyle": "round,pad=.25", "fc": "white", "ec": "none", "alpha": .94})
        if result is detour:
            ax.scatter(*surveyed.morgan_location, marker="x", color="#b43242", s=90, linewidth=2.6, zorder=10)
        ax.plot([east - 31, east - 6], [south + 8] * 2, color="#435868", lw=1.4)
        ax.text(east - 18.5, south + 10, "25 m", fontsize=8, color="#435868", ha="center")
        ax.set_title(f"{title}   {result['distance_m']:.2f} m", loc="left", color=color, size=11, pad=10, weight="bold")
        ax.set(xlim=(west, east), ylim=(south, north), aspect="equal", xticks=[], yticks=[])
        for side in ax.spines.values():
            side.set_color("#d8e0e5")
    delta = detour["distance_m"] - normal["distance_m"]
    fig.text(.061, .915, "Widener Library · 同一入口的院门绕行", size=20, weight="bold", color="#162f43")
    fig.text(.061, .865, f"备用路线增加 {delta:.2f} m，经过带台阶的院内连接", size=11, color="#455d70")
    fig.text(.061, .059, "真实地图与测绘接近点。院门封闭和图书馆日程为受控输入。",
             size=9, color="#455d70")
    fig.text(.061, .030, "© OpenStreetMap contributors · ODbL 1.0  |  Harvard Campus Map Walking",
             size=8, color="#455d70")
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=300, facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("evidence", "campus", "crosswalk", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    draw(args.evidence, args.campus, args.crosswalk, args.output)
