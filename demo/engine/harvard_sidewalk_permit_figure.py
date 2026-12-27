"""Map the 48 JFK permit address, city parking polygons and reviewed routes."""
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
from harvard_graph import PROJECT
from harvard_jfk_extension import extend_jfk


def draw(args):
    graph = extend_jfk(load_reviewed_graph(args.crosswalks), args.jfk)
    rows = json.loads(args.browser.read_bytes())
    parks = json.loads(args.meters.read_bytes())
    xy = next(p["xy"] for p in rows["usable_permit_rows"] if p["id"] == "1219790")
    x, y = xy
    viewing = box(x - 43, y - 48, x + 61, y + 49)
    paper, teal, red, ink = "#f7f6ed", "#267365", "#a74b3b", "#234139"
    fig, ax = plt.subplots(figsize=(8.7, 6.55), facecolor=paper)
    fig.subplots_adjust(left=.05, right=.95, top=.78, bottom=.16)
    ax.set_facecolor(paper)
    ax.set_xlim(viewing.bounds[0], viewing.bounds[2])
    ax.set_ylim(viewing.bounds[1], viewing.bounds[3])
    ax.set_aspect("equal")
    ax.set(xticks=[], yticks=[])
    ax.spines[:].set_visible(False)
    road, walk = [], []
    for way in graph.ways.values():
        ids, tags = way["nodes"], way.get("tags", {})
        line = [graph.positions[n] for n in ids]
        if len(line) < 2 or not LineString(line).intersects(viewing):
            continue
        if len(ids) >= 4 and ids[0] == ids[-1] and tags.get("building"):
            ax.fill(*zip(*line), color="#e3ddcb", edgecolor="#b9c1b3", linewidth=.55)
        elif tags.get("highway") in {"footway", "steps", "path", "pedestrian"}:
            walk.append(line)
        elif tags.get("highway"):
            road.append(line)
    ax.add_collection(LineCollection(road, colors="#d1ccbc", lw=2, zorder=2))
    ax.add_collection(LineCollection(walk, colors="#94a595", lw=.8, zorder=3))
    for parcel in parks:
        for poly in parcel["the_geom"]["coordinates"]:
            ax.fill(*zip(*(PROJECT.transform(*p) for p in poly[0])), color="#d29a5f", edgecolor=red,
                    linewidth=.8, zorder=4)
    ax.plot(*zip(*rows["initial_route"]["route"]), color=teal, lw=3.2, zorder=6)
    ax.scatter(x, y, color=red, edgecolor=paper, s=70, zorder=7)
    ax.annotate("48 JFK St\nPermit address", xy, textcoords="offset points", xytext=(31, -21),
                color=red, fontsize=10, arrowprops={"arrowstyle": "-", "color": red}, zorder=8,
                bbox={"fc": paper, "ec": "none", "pad": 3})
    ax.plot([x - 37, x - 27], [y - 40, y - 40], lw=1.3, color=ink)
    ax.text(x - 37, y - 39, "10 m", color=ink, fontsize=9)
    ax.text(.94, .93, "↑ N", transform=ax.transAxes, color=ink, ha="right", fontsize=10)
    fig.text(.07, .90, "A sidewalk permit along a real Harvard walk", fontsize=21, color=ink, weight="bold")
    fig.text(.07, .838, "48 JFK Street · two official parking polygons locate the likely work frontage", fontsize=11, color=ink)
    handles = [Line2D([], [], color=teal, lw=3, label="Route near permit address"),
               Line2D([], [], marker="s", ls="", color="#d29a5f", label="City parking spaces")]
    fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(.060, .093), ncol=2, frameon=False,
               fontsize=9, labelcolor=ink)
    fig.text(.07, .048, "Permit address and parking evidence do not establish the occupied sidewalk or times on site.\n"
             "© OpenStreetMap contributors, ODbL · City of Cambridge permit table and parking geodata", color=ink, fontsize=8.5)
    for suffix in ("png", "pdf"):
        fig.savefig(args.output.with_suffix(f".{suffix}"), dpi=220)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("browser", "meters", "crosswalks", "jfk", "output"):
        parser.add_argument(name, type=Path)
    draw(parser.parse_args())
