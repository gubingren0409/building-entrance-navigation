"""Plot paired walking routes from the same JFK Street origin."""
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
from harvard_eliot_house import eliot_house_choice
from harvard_jfk_detour import FRONTAGE_PAIRS, extend_links
from harvard_jfk_extension import extend_jfk


def draw(args):
    graph = extend_links(extend_jfk(load_reviewed_graph(args.crosswalks), args.jfk), json.loads(args.detour.read_bytes()))
    if args.eliot_crossing:
        graph = extend_links(graph, json.loads(args.eliot_crossing.read_bytes()), eliot=True)
    receipts = json.loads(args.browser.read_bytes())
    normal = receipts["normal"]
    detour = receipts["after_reviewed_closure" if args.official_review else "user_detour"]
    assert normal["start"] == detour["start"] and normal["door"]["node"] == detour["door"]["node"]
    paper, green, grey, amber, ink = "#f7f6ed", "#267365", "#858a7a", "#a8632d", "#234139"
    fig, (local_ax, full_ax) = plt.subplots(1, 2, figsize=(13.1, 6.5), facecolor=paper)
    fig.subplots_adjust(left=.05, right=.95, top=.77, bottom=.170, wspace=.22)
    routes = [normal["route"], detour["route"]]
    xs, ys = zip(*(routes[0]+routes[1]))
    x, y = normal["start"]
    local = box(x-60, y-45, x+85, y+105) if args.eliot_crossing else box(x-42, y-59, x+58, y+72)
    full = box(min(xs)-26, min(ys)-26, max(xs)+27, max(ys)+26)
    for ax, limits in ((local_ax, local), (full_ax, full)):
        ax.set_facecolor(paper)
        ax.set_aspect("equal")
        ax.set_xlim(limits.bounds[0], limits.bounds[2])
        ax.set_ylim(limits.bounds[1], limits.bounds[3])
        ax.set(xticks=[], yticks=[])
        ax.spines[:].set_visible(False)
        paths = []
        if args.eliot_crossing:
            for _, kind, points, _, _ in graph.jfk_background:
                if len(points) < 2 or not LineString(points).intersects(limits):
                    continue
                if kind == "green" and points[0] == points[-1]:
                    ax.fill(*zip(*points), color="#e1ead9", linewidth=0, zorder=0)
                elif kind == "street":
                    ax.plot(*zip(*points), color="#e8e0ce", lw=3.1, zorder=0)
        for way in graph.ways.values():
            ids, tags = way["nodes"], way.get("tags", {})
            points = [graph.positions[n] for n in ids]
            if len(points) < 2 or not LineString(points).intersects(limits):
                continue
            if len(ids) >= 4 and ids[0] == ids[-1] and tags.get("building"):
                ax.fill(*zip(*points), color="#e3ddcb", edgecolor="#bec6b5", linewidth=.5)
            elif tags.get("highway") in {"footway", "pedestrian", "path", "steps"}:
                paths.append(points)
        ax.add_collection(LineCollection(paths, colors="#a8b4a6", lw=.65, zorder=1))
        ax.plot(*zip(*normal["route"]), color=grey, lw=2.7, linestyle="--", zorder=2)
        ax.plot(*zip(*detour["route"]), color=green, lw=2.7, zorder=3)
        ax.scatter(*normal["start"], color="#2f5f87", edgecolor=paper, linewidth=1, s=46, zorder=6)
        span = 10 if ax is local_ax else 50
        px = limits.bounds[0] + .08*(limits.bounds[2]-limits.bounds[0]) if ax is local_ax else limits.bounds[2] - 75
        py = limits.bounds[1] + .08*(limits.bounds[3]-limits.bounds[1])
        ax.plot([px, px+span], [py, py], color=ink, lw=1.15)
        ax.annotate(f"{span} m", (px, py), xytext=(0, 3), textcoords="offset points", fontsize=9, color=ink)
        ax.text(.97, .95, "↑ N", color=ink, fontsize=9, transform=ax.transAxes, ha="right")
    frontage = (eliot_house_choice(graph)["segments"] if args.eliot_crossing
                else [[graph.positions[n] for n in pair] for pair in FRONTAGE_PAIRS])
    local_ax.add_collection(LineCollection(frontage, colors=amber, lw=3.5, linestyles="dotted", zorder=4))
    start_label_offset = (12, -12) if args.eliot_crossing else (-28, -18)
    local_ax.annotate("Same start", normal["start"], xytext=start_label_offset, textcoords="offset points",
                      fontsize=9, color="#2f5f87", bbox={"fc": paper, "ec": "none", "pad": 1})
    if args.eliot_crossing:
        crossing = graph.positions[11728621869]
        local_ax.annotate("Signalized crossing", crossing, xytext=(-75, -25), textcoords="offset points",
                          fontsize=8.5, color=ink, arrowprops={"arrowstyle": "-", "color": ink, "lw": .8},
                          bbox={"fc": paper, "ec": "none", "pad": 1})
        local_ax.text(x+34, y+17, "Eliot House", fontsize=9, color=ink, ha="center")
        local_ax.text(x+29, y-27, "Memorial Drive", fontsize=8.5, color=ink, ha="center")
    full_ax.scatter(*normal["route"][-1], color=green, edgecolor=paper, linewidth=1, s=45, zorder=6)
    full_ax.annotate("Morgan Gate", normal["route"][-1], xytext=(-7, 12), textcoords="offset points", ha="right",
                     fontsize=10, color=green, bbox={"fc": paper, "ec": "none", "pad": 1})
    local_title = "Permanent JFK crossing at Memorial Drive" if args.eliot_crossing else "Where the paths diverge near 48 JFK"
    title = "A walking alternative on the other side of JFK Street" if args.eliot_crossing else "A walking detour around the 48 JFK frontage"
    if args.official_review:
        title = "A dated JFK sidewalk closure changes the walking route"
    fig.text(.25, .789, local_title, ha="center", color=ink, fontsize=12)
    fig.text(.75, .789, "Both routes reach the same Yard gate", ha="center", color=ink, fontsize=12)
    fig.text(.065, .91, title, fontsize=23, weight="bold", color=ink)
    fig.text(.065, .847, f"Same starting point and access profile · {normal['distance_m']:.1f} m → {detour['distance_m']:.1f} m",
             fontsize=12, color=ink)
    labels = ("Before archive arrival", "Automatic detour", "Reviewed sidewalk closure") if args.official_review else (
        "Usual route", "User-selected detour", "Sidewalk avoided by preference")
    styles = [Line2D([], [], color=grey, ls="--", lw=2.7, label=labels[0]),
              Line2D([], [], color=green, lw=2.7, label=labels[1]),
              Line2D([], [], color=amber, ls=":", lw=4, label=labels[2])]
    fig.legend(handles=styles, ncol=3, loc="lower left", bbox_to_anchor=(.056, .108), frameon=False,
               fontsize=10, labelcolor=ink)
    footer = ("June 16, 2025 Cambridge minutes · reviewed mapping on a later map · controlled clock and Yard access\n"
              "Map © OpenStreetMap contributors, ODbL · Cambridge pavement markings") if args.official_review else (
        "The permit identifies a possible work area. The orange line shows the selected map preference.\n"
        "Map © OpenStreetMap contributors, ODbL · Cambridge pavement-marking and permit records")
    fig.text(.065, .050, footer, fontsize=9, color=ink)
    for suffix in ("png", "pdf"):
        fig.savefig(args.output.with_suffix(f".{suffix}"), dpi=220)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("browser", "crosswalks", "jfk", "detour", "output"):
        parser.add_argument(k, type=Path)
    parser.add_argument("--eliot-crossing", type=Path)
    parser.add_argument("--official-review", action="store_true", help="Label the historical official PDF replay")
    draw(parser.parse_args())
