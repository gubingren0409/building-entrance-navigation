"""Draw the official Brattle notice replay and measured warm-refresh delays."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from shapely.geometry import LineString, box

from harvard_crosswalk_network import load_reviewed_graph
from harvard_jfk_detour import extend_links
from harvard_jfk_extension import extend_jfk


def draw(args):
    graph = extend_links(extend_jfk(load_reviewed_graph(args.crosswalks), args.jfk), json.loads(args.detour.read_bytes()))
    replay = json.loads(args.browser.read_bytes())
    timing = json.loads(args.timings.read_bytes())["summary"]
    before, closed, after = (replay[k] for k in ("browser_path_before", "after_active_notice", "after_authenticated_schedule_recheck"))
    assert before["route"] == after["route"] and before["door"]["node"] == closed["door"]["node"]
    paper, ink, teal, grey, clay = "#f7f6ed", "#234139", "#267365", "#7a8174", "#a4523e"
    fig, (map_ax, timing_ax) = plt.subplots(1, 2, figsize=(13, 6.7), facecolor=paper,
                                           gridspec_kw={"width_ratios": [1.25, 1]})
    fig.subplots_adjust(left=.06, right=.95, top=.79, bottom=.22, wspace=.31)
    for ax in (map_ax, timing_ax):
        ax.set_facecolor(paper)
        ax.spines[:].set_visible(False)
    xs, ys = zip(*(before["route"]+closed["route"]))
    bounds = box(min(xs)-28, min(ys)-28, max(xs)+34, max(ys)+24)
    map_ax.set_xlim(bounds.bounds[0], bounds.bounds[2])
    map_ax.set_ylim(bounds.bounds[1], bounds.bounds[3])
    map_ax.set(xticks=[], yticks=[])
    map_ax.set_aspect("equal")
    sidewalks = []
    for way in graph.ways.values():
        nodes, tags = way["nodes"], way.get("tags", {})
        points = [graph.positions[n] for n in nodes]
        if len(nodes) < 2 or not LineString(points).intersects(bounds):
            continue
        if len(nodes) >= 4 and nodes[0] == nodes[-1] and tags.get("building"):
            map_ax.fill(*zip(*points), color="#e2dcca", edgecolor="#c6c8b7", linewidth=.45)
        elif tags.get("highway") in {"footway", "path", "steps", "pedestrian"}:
            sidewalks.append(points)
    map_ax.add_collection(LineCollection(sidewalks, colors="#a1b297", lw=.7, zorder=2))
    map_ax.plot(*zip(*before["route"]), color=grey, lw=2.4, linestyle="--", zorder=3)
    map_ax.plot(*zip(*closed["route"]), color=teal, lw=2.9, zorder=4)
    for entry in closed["source_status"]["restriction_lines"]:
        map_ax.plot(*zip(*entry["coordinates"]), color=clay, lw=3.8, zorder=5)
    for xy, label, offset, align in ((before["route"][0], "Harvard Square", (3, -14), "left"),
                                     (before["route"][-1], "Widener entrance approach", (-9, 10), "right")):
        map_ax.scatter(*xy, color=ink, edgecolor=paper, lw=1, s=40, zorder=7)
        map_ax.annotate(label, xy, xytext=offset, ha=align, textcoords="offset points", fontsize=9.5, color=ink,
                        bbox={"fc": paper, "ec": "none", "pad": 2}, zorder=8)
    map_ax.text(.95, .94, "↑ N", transform=map_ax.transAxes, color=ink, ha="right", fontsize=9)
    x, y = bounds.bounds[0]+9, bounds.bounds[1]+9
    map_ax.plot([x, x+25], [y, y], color=ink, lw=1.3)
    map_ax.annotate("25 m", (x,y), xytext=(0,3), textcoords="offset points", fontsize=8.5, color=ink)
    map_ax.set_title("Both routes end at the same entrance", loc="left", fontsize=12, color=ink)

    for i, (delay, stats) in enumerate(timing.items()):
        for axis_offset, mode, color in ((-.16, "wait", grey), (.16, "early", teal)):
            ms = 1000*stats[mode]["p50_s"]
            timing_ax.barh(i+axis_offset, ms, height=.25, color=color, zorder=3)
            timing_ax.text(ms+9, i+axis_offset, f"{ms:.0f}", color=ink, fontsize=9, va="center")
    timing_ax.set_yticks(list(range(len(timing))), [f"{float(delay)*1000:.0f} ms held" for delay in timing])
    timing_ax.set_xlim(0, 710)
    timing_ax.invert_yaxis()
    timing_ax.set_xlabel("Notice receipt to detour · median (ms)", color=ink)
    timing_ax.set_title("Waiting for optional news discovery", loc="left", color=ink, fontsize=12)
    timing_ax.tick_params(length=0, colors=ink)
    timing_ax.grid(axis="x", color="#d4ddcf", zorder=1)
    fig.text(.06, .931, "A city notice changes an active walking route", fontsize=24, weight="bold", color=ink)
    fig.text(.06, .869, f"Cambridge Brattle crossing archive · {before['distance_m']:.1f} m → {closed['distance_m']:.1f} m → {after['distance_m']:.1f} m",
             fontsize=12, color=ink)
    styles = [Line2D([], [], color=grey, lw=2.4, ls="--", label="Original and restored route"),
              Line2D([], [], color=teal, lw=2.8, label="Detour"),
              Line2D([], [], color=clay, lw=3, label="Closed crossings")]
    fig.legend(handles=styles, frameon=False, ncol=3, loc="lower left", bbox_to_anchor=(.05, .119), labelcolor=ink)
    timing_styles = [Line2D([], [], marker="s", color=color, linestyle="None", label=label)
                     for color, label in ((grey, "Full batch"), (teal, "Verified closure first"))]
    fig.legend(handles=timing_styles, frameon=False, ncol=2, loc="lower left", bbox_to_anchor=(.60, .119), labelcolor=ink)
    fig.text(.06,.064,"Controlled notice delivery and historical clock · six paired runs per imposed discovery delay\n"
             "Map © OpenStreetMap contributors, ODbL · City of Cambridge official notice", color=ink, fontsize=9)
    for suffix in ("png", "pdf"):
        fig.savefig(args.output.with_suffix(f".{suffix}"), dpi=220)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("browser", "timings", "crosswalks", "jfk", "detour", "output"):
        parser.add_argument(k, type=Path)
    draw(parser.parse_args())
