"""Draw where the holdback certificate worked and what the trial timed."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.collections import LineCollection

from harvard_crosswalk_network import load_reviewed_graph
from harvard_jfk_extension import extend_jfk


PAPER = "#f7f6ed"
INK = "#233e35"
TEAL = "#267365"
RED = "#aa4f43"
GREY = "#928c7b"


def draw(args):
    trial = json.loads(args.trial.read_bytes())
    scope = json.loads(args.scope.read_bytes())
    graph = extend_jfk(load_reviewed_graph(args.crosswalks), args.jfk)
    assert graph.version == scope["graph_version"] == trial["pairs"][0]["scoped"]["graph_version"]
    raw = next(p["scoped"]["queries_during_hold"] for p in trial["pairs"] if p["scoped"]["outcome"] == "active")
    cases = {row["case"]: row for row in scope["results"]}
    north = raw["Dexter sidewalk"]["route"]
    south = cases["Harvard Square"]
    assert raw["Dexter sidewalk"]["pending_scope"] and not raw["Harvard Square"]["pending_scope"]
    closure = [list(graph.segments[i].coords) for i in scope["scope_arc_ids"]]
    reference = south["open_graph"]["route"]
    points = north["route"] + reference + [p for line in closure for p in line]
    xs, ys = zip(*points)
    fig, (map_ax, bars) = plt.subplots(1, 2, figsize=(13.6, 6.75), gridspec_kw={"width_ratios": [1.23, 1]})
    fig.patch.set_facecolor(PAPER)
    fig.subplots_adjust(left=.06, right=.95, top=.79, bottom=.235, wspace=.30)
    for ax in (map_ax, bars):
        ax.set_facecolor(PAPER)
        ax.spines[:].set_visible(False)
    map_ax.set_xlim(min(xs) - 27, max(xs) + 32)
    map_ax.set_ylim(min(ys) - 25, max(ys) + 32)
    map_ax.set_aspect("equal", adjustable="box")
    map_ax.set(xticks=[], yticks=[])
    roads, walks = [], []
    for way in graph.ways.values():
        tags = way.get("tags", {})
        nodes = way["nodes"]
        line = [graph.positions[n] for n in nodes]
        if len(nodes) >= 4 and nodes[0] == nodes[-1] and tags.get("building"):
            map_ax.fill(*zip(*line), color="#e0dac9", edgecolor="#bfc7b7", linewidth=.5)
        elif len(line) > 1 and tags.get("highway") in {"footway", "path", "steps", "pedestrian", "cycleway"}:
            walks.append(line)
        elif len(line) > 1 and tags.get("highway"):
            roads.append(line)
    map_ax.add_collection(LineCollection(roads, colors="#d6d4c6", linewidths=1.6))
    map_ax.add_collection(LineCollection(walks, colors="#a9b9ad", linewidths=.45))
    map_ax.plot(*zip(*reference), color=GREY, linestyle="--", lw=2.2, zorder=4)
    map_ax.add_collection(LineCollection(closure, colors=RED, linewidths=3.4, zorder=5, capstyle="round"))
    map_ax.plot(*zip(*north["route"]), color=TEAL, lw=3, zorder=6, solid_capstyle="round")
    labels = [
        (north["route"][0], "Dexter sidewalk", TEAL, (-82, -21)),
        (north["route"][-1], "Morgan Gate", TEAL, (12, -9)),
        (reference[0], "Harvard Square", INK, (-6, 13)),
    ]
    for point, label, color, offset in labels:
        map_ax.scatter(*point, color=color, edgecolor=PAPER, lw=1, s=40, zorder=7)
        map_ax.annotate(label, point, xytext=offset, textcoords="offset points", color=color, fontsize=10, zorder=8,
                        bbox={"fc": PAPER, "ec": "none", "pad": 1})
    x, y = min(xs) - 14, min(ys) - 14
    map_ax.plot([x, x+25], [y, y], color=INK, linewidth=1.2)
    map_ax.text(x, y + 1.8, "25 m", color=INK, fontsize=8)
    map_ax.text(.97, .94, "↑ N", transform=map_ax.transAxes, color=INK, ha="right")
    map_ax.set_title("A crosswalk closure can affect one walk and spare another", loc="left", color=INK, fontsize=12)

    timing = trial["early_route_latency"]
    for i, (label, row) in enumerate(timing.items()):
        for j, (key, color) in enumerate((("first_usable_full_s", GREY), ("first_usable_scoped_s", TEAL))):
            value = 1000 * row[key]["p50_s"]
            y = i + (.17 if j else -.17)
            bars.barh(y, value, height=.26, color=color, zorder=3)
            bars.text(value + 8, y, f"{value:.0f}", va="center", color=INK, fontsize=10)
    bars.set_yticks(range(len(timing)), ["Sidewalk", "Second approach", "Third approach"])
    bars.invert_yaxis()
    bars.tick_params(length=0, colors=INK)
    bars.set_xlim(0, 560)
    bars.set_xlabel("Median first usable route (ms)", color=INK)
    bars.set_title("Dexter · same inputs and 450 ms publisher hold", loc="left", color=INK, fontsize=12)
    bars.grid(axis="x", color="#d7ddd0", lw=.8, zorder=0)

    fig.text(.06, .93, "When a walking route can be released early", fontsize=25, weight="bold", color=INK)
    fig.text(.06, .865, "Harvard Yard · optimistic and closure-aware searches agree before a source completes",
             fontsize=12, color=INK)
    fig.text(.065, .132, "━ Route can be released", color=TEAL, fontsize=10)
    fig.text(.22, .132, "-- Route must wait", color=GREY, fontsize=10)
    fig.text(.34, .132, "━ Potential crosswalk closure", color=RED, fontsize=10)
    fig.text(.58, .132, "■ Wait for full fixed review", color=GREY, fontsize=10)
    fig.text(.765, .132, "■ Scope-checked trial", color=TEAL, fontsize=10)
    fig.text(.06, .066, "Map © OpenStreetMap contributors, ODbL · publisher delay and closure outcomes controlled · 24 paired runs per Dexter origin",
             color=INK, fontsize=9)
    for suffix in ("png", "pdf"):
        fig.savefig(args.output.with_suffix(f".{suffix}"), dpi=220, facecolor=PAPER)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("trial", "scope", "crosswalks", "jfk", "output"):
        parser.add_argument(name, type=Path)
    draw(parser.parse_args())
