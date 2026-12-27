"""Draw the Eliot–Harvard topology check using its frozen source geometry."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from matplotlib.ticker import NullLocator
from shapely.geometry import LineString

from harvard_crosswalk_network import load_reviewed_graph
from harvard_eliot_corridor_probe import DECKS, load_snapshot, network, reachable
from harvard_jfk_extension import extend_jfk


COLORS = {"paper": "#f7f7ee", "base": "#2b695e", "roads": "#ddd9c9", "paths": "#9bafa4",
          "landing": "#426ca4", "gap": "#704a80", "reported_closed": "#aa433a", "candidate": "#bb711e",
          "ink": "#1a352d", "water": "#d9e9e7"}


def line_group(ax, paths, color, width, zorder, linestyle="solid"):
    ax.add_collection(LineCollection(paths, colors=color, linewidths=width, zorder=zorder, linestyles=linestyle,
                                     capstyle="round", joinstyle="round"))


def base_map(ax, ways, xy):
    ax.set_facecolor(COLORS["paper"])
    ax.set_aspect("equal", adjustable="box")
    ax.xaxis.set_major_locator(NullLocator())
    ax.yaxis.set_major_locator(NullLocator())
    for spine in ax.spines.values():
        spine.set_color("#d7ded3")
    roads, paths = [], []
    for way in ways.values():
        tags, chain = way["tags"], way["nodes"]
        if len(chain) < 2:
            continue
        points = [xy[node] for node in chain]
        if tags.get("highway") in {"footway", "path", "cycleway", "steps", "pedestrian"}:
            paths.append(points)
        elif tags.get("highway"):
            roads.append(points)
        elif len(chain) > 3 and chain[0] == chain[-1]:
            if tags.get("natural") == "water":
                ax.fill(*zip(*points), color=COLORS["water"], linewidth=0, zorder=0)
            elif tags.get("leisure") == "park" or tags.get("landuse") == "grass":
                ax.fill(*zip(*points), color="#e6eddc", linewidth=0, zorder=0)
    line_group(ax, roads, COLORS["roads"], .65, 1)
    line_group(ax, paths, COLORS["paths"], .45, 2)


def set_view(ax, points, xpad=70, ypad=70):
    xs, ys = zip(*points)
    ax.set_xlim(min(xs) - xpad, max(xs) + xpad)
    ax.set_ylim(min(ys) - ypad, max(ys) + ypad)


def label(ax, xy, text, offset=(4, 6), color=None):
    ax.annotate(text, xy, xytext=offset, textcoords="offset points", color=color or COLORS["ink"],
                fontsize=9, weight="medium", zorder=10, bbox={"boxstyle": "round,pad=.27", "fc": COLORS["paper"],
                                                              "ec": "none", "alpha": .92})


def trace_points(edges, xy):
    return [xy[edges[0]["from"]], *(xy[edge["to"]] for edge in edges)]


def map_reference(ax, meters):
    x_min, x_max = ax.get_xlim()
    y_min, y_max = ax.get_ylim()
    start = x_min + .045 * (x_max - x_min), y_min + .045 * (y_max - y_min)
    ax.plot((start[0], start[0] + meters), (start[1], start[1]), color=COLORS["ink"], linewidth=1.4, zorder=10)
    label(ax, start, f"{meters} m", offset=(0, 3))
    ax.text(.94, .94, "↑ N", transform=ax.transAxes, fontsize=9, color=COLORS["ink"], ha="right", va="top",
            bbox={"boxstyle": "round,pad=.26", "fc": COLORS["paper"], "ec": "none", "alpha": .92})


def make_figure(snapshot, result, crosswalks, jfk, output):
    digest, nodes, ways, xy = load_snapshot(snapshot)
    report = json.loads(result.read_bytes())
    base = extend_jfk(load_reviewed_graph(crosswalks), jfk)
    if (digest, base.version) != (report["snapshot_sha256"], report["base_graph_version"]):
        raise ValueError("Map sources differ from the topology check")
    figure, (overview, detail) = plt.subplots(1, 2, figsize=(13.5, 7.1), gridspec_kw={"width_ratios": [1.48, 1]})
    figure.patch.set_facecolor(COLORS["paper"])
    figure.subplots_adjust(left=.045, right=.97, bottom=.19, top=.8, wspace=.095)
    figure.text(.045, .936, "Eliot Bridge to Harvard Yard", fontsize=24, color=COLORS["ink"], weight="bold")
    figure.text(.045, .882, "Route coverage and evidence check · 25 Dec 2026", fontsize=12, color="#50695f")

    for ax in (overview, detail):
        base_map(ax, ways, xy)
        north, south = DECKS["north"], DECKS["south"]
        line_group(ax, [[xy[north[1]], xy[north[2]]]], COLORS["reported_closed"], 3, 5)
        line_group(ax, [[xy[south[1]], xy[south[2]]]], "#4a8d75", 3, 5)

    core_segments = [([base.positions[u], base.positions[v]]) for u, v in base.physical]
    line_group(overview, core_segments, COLORS["base"], 1.8, 5)
    broader = network(ways, nodes, xy, False)
    reachable_nodes = reachable({DECKS[side][2] for side in DECKS}, broader)
    landing_segments = [[xy[u], xy[v]] for u in sorted(reachable_nodes) for v, _, _, _ in broader.get(u, ()) if u < v]
    line_group(overview, landing_segments, COLORS["landing"], 1.35, 4)
    gap = report["nearest_component_endpoints_geometry_only"]["north"][0]
    a, b = (xy[gap[part]["node"]] for part in ("shore", "campus"))
    overview.scatter([a[0], b[0]], [a[1], b[1]], c=COLORS["gap"], s=18, zorder=7)
    line_group(overview, [[a, b]], COLORS["gap"], 1.2, 7, "dashed")
    focus = tuple((u + v) / 2 for u, v in zip(a, b, strict=True))
    label(overview, focus, f"Strict-graph gap · {gap['gap_m']:.1f} m", offset=(10, 12), color=COLORS["gap"])
    label(overview, xy[DECKS["north"][1]], "Eliot Bridge", offset=(-25, -21))
    label(overview, base.positions[7628615195], "JFK approach", offset=(-25, -20))
    label(overview, base.positions[7628615011], "Harvard Square", offset=(-30, 10))
    broad = report["routes"]["broader_osm_candidate"]
    campus_candidates = [trace_points(broad[side]["edges"], xy) for side in DECKS]
    line_group(overview, campus_candidates, COLORS["candidate"], 1.75, 6, "dashed")
    all_points = [base.positions[node] for node in base.vertices] + [xy[DECKS["north"][2]], a, b]
    set_view(overview, all_points, xpad=100, ypad=100)
    map_reference(overview, 100)
    overview.set_title("Harvard/JFK · riverfront candidates need review", loc="left", fontsize=12, color=COLORS["ink"], pad=12)

    transfer = broad["cambridge_approach_between_decks"]
    route_points = trace_points(transfer["edges"], xy)
    line_group(detail, [route_points], COLORS["candidate"], 2.5, 6, "dashed")
    unmarked = {edge["way"] for edge in transfer["edges"] if ways[edge["way"]]["tags"].get("crossing") == "unmarked"}
    for index, way in enumerate(sorted(unmarked)):
        line = LineString([xy[node] for node in ways[way]["nodes"]])
        point = line.interpolate(.5, normalized=True).coords[0]
        detail.scatter(*point, color=COLORS["candidate"], edgecolor="white", linewidth=1.2, s=60, zorder=8)
        if index == 0:
            label(detail, point, "Unmarked crossings", offset=(-42, -29), color=COLORS["candidate"])
    label(detail, xy[north[2]], "North sidewalk", offset=(6, 11), color=COLORS["reported_closed"])
    label(detail, xy[south[2]], "South sidewalk", offset=(7, -19))
    set_view(detail, [*route_points, xy[north[1]], xy[south[1]]], 55, 58)
    map_reference(detail, 50)
    detail.set_title(f"Cambridge · {transfer['meters']:.0f} m map candidate", loc="left", fontsize=12, color=COLORS["ink"], pad=12)

    styles = [(COLORS["base"], "Active Harvard/JFK graph", "-"), (COLORS["landing"], "OSM approach components", "-"),
              (COLORS["reported_closed"], "North sidewalk closure", "-"), (COLORS["candidate"], "Research candidate", "--")]
    handles = [Line2D([0], [0], color=color, lw=2.5, ls=style, label=name) for color, name, style in styles]
    figure.legend(handles=handles, ncol=4, loc="lower left", bbox_to_anchor=(.038, .11), frameon=False,
                  fontsize=9, columnspacing=2.6, labelcolor=COLORS["ink"])
    figure.text(.045, .062, "Map © OpenStreetMap contributors, ODbL · Closure source: MassDOT public advisory",
                fontsize=9, color="#50695f")
    figure.text(.045, .033, "Map connectivity probe. Field access and the Cambridge works boundary remain unverified.",
                fontsize=9, color="#50695f")
    for suffix in ("png", "pdf"):
        figure.savefig(output.with_suffix(f".{suffix}"), dpi=220, facecolor=figure.get_facecolor())
    plt.close(figure)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("result", type=Path)
    parser.add_argument("crosswalks", type=Path)
    parser.add_argument("jfk", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    make_figure(args.snapshot, args.result, args.crosswalks, args.jfk, args.output)
