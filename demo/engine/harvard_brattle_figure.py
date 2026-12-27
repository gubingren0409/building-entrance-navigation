"""Draw the replayed Brattle routes from the saved responses and reviewed map."""
from pathlib import Path
import argparse
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection, PolyCollection

from harvard_crosswalk_network import BRATTLE_CROSSINGS, load_reviewed_graph


def draw(folder, out):
    evidence = json.loads((folder / "brattle_replay.json").read_bytes())
    graph = load_reviewed_graph(folder / "brattle_reviewed_osm.json")
    before, closure, _ = evidence["frames"]
    routes = [row["result"]["route"] for row in (before, closure)]
    xs, ys = zip(*(point for route in routes for point in route))
    bounds = min(xs)-18, max(xs)+18, min(ys)-42, max(ys)+30
    polygons, roads, ways = [], [], []
    for way in graph.ways.values():
        tags = way.get("tags", {})
        coords = [graph.positions[n] for n in way["nodes"]]
        if tags.get("building") and len(coords) >= 4 and coords[0] == coords[-1]:
            polygons.append(coords)
        elif tags.get("highway") in {"primary", "secondary", "tertiary", "residential", "unclassified"}:
            roads.append(coords)
        elif tags.get("highway") in {"footway", "pedestrian", "steps", "path"}:
            ways.append(coords)
    fig, axes = plt.subplots(1, 2, figsize=(11.7, 5.0), facecolor="#f7f8f4")
    specs = ((before, "Before and after the published window", "#136f72"),
             (closure, "During the published window", "#a75b20"))
    for ax, (row, title, color) in zip(axes, specs):
        route = row["result"]["route"]
        ax.set_facecolor("#edf1e7")
        ax.add_collection(LineCollection(roads, colors="#fffdf7", linewidths=3.5))
        ax.add_collection(LineCollection(ways, colors="#9da99b", linewidths=.5, alpha=.7))
        ax.add_collection(PolyCollection(polygons, facecolors="#d8dcd1", edgecolors="#b6baad", linewidths=.4))
        lon, lat = zip(*route)
        ax.plot(lon, lat, color="white", lw=5.6, solid_joinstyle="round", zorder=7)
        ax.plot(lon, lat, color=color, lw=3.0, solid_joinstyle="round", zorder=8)
        for point, label, fill, shift, align in (
            (route[0], "Harvard Coop", "#245d96", (5, -16), "left"),
            (route[-1], "Widener south door approach", "#65476f", (-8, 10), "right"),
        ):
            ax.scatter(*point, color=fill, edgecolor="white", linewidth=.8, s=28, zorder=10)
            ax.annotate(label, point, xytext=shift, textcoords="offset points", fontsize=8,
                        color="#20312b", weight="semibold", ha=align,
                        bbox={"boxstyle":"round,pad=.24", "fc":"#fffdf7", "ec":"none", "alpha":.93}, zorder=11)
        if row is closure:
            for key in sorted(BRATTLE_CROSSINGS):
                points = [graph.positions[n] for n in graph.reviewed_visual_walks[key]]
                cx, cy = zip(*points)
                ax.plot(cx, cy, color="white", lw=4.2, zorder=8)
                ax.plot(cx, cy, color="#a43e36", lw=2.4, ls=(0,(2,1.5)), zorder=9)
            ax.text(.04, .91, "Two Brattle crossings restricted", transform=ax.transAxes,
                    color="#88342b", fontsize=8, bbox={"fc":"#fffdf7","ec":"none","pad":3})
        ax.set_title(title, loc="left", fontsize=11, weight="semibold", color="#263a32", pad=11)
        distance = row["result"]["distance_m"]
        ax.text(.04, .06, f"{distance:.2f} m", transform=ax.transAxes, fontsize=13, weight="bold",
                color=color, bbox={"fc":"#fffdf7","ec":"none","pad":4})
        left, right, bottom, top = bounds
        ax.plot([right-61, right-11], [bottom+11]*2, color="#30463d", lw=1.1)
        ax.text(right-36,bottom+16,"50 m",ha="center",fontsize=7,color="#30463d")
        ax.set(xlim=(left,right), ylim=(bottom,top), aspect="equal")
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_color("#c4cabe")
    delta = closure["result"]["distance_m"] - before["result"]["distance_m"]
    fig.text(.055, .942, "Harvard Square to Widener Library", fontsize=16, weight="bold", color="#253a31")
    fig.text(.055, .890, f"October 1, 2026 published closure · same destination · detour +{delta:.2f} m",
             fontsize=10, color="#495b53")
    fig.text(.055, .025, "Schedule replay with controlled library and Yard access. Map © OpenStreetMap contributors (ODbL).",
             fontsize=8, color="#53625a")
    fig.subplots_adjust(left=.055, right=.97, top=.85, bottom=.075, wspace=.12)
    out.mkdir(parents=True, exist_ok=True)
    fig.savefig(out / "brattle_closure_detour.png", dpi=240, facecolor=fig.get_facecolor())
    fig.savefig(out / "brattle_closure_detour.pdf", facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    draw(args.evidence, args.output)
