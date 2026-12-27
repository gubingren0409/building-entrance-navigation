"""Render the controlled Quincy Street comparison on the verified OSM snapshot."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
import numpy as np

from harvard_graph import PROJECT
from harvard_quincy_sidewalk_review import WEST_SIDE, load_pedestrian_graph


def draw(results, osm, output):
    evidence = json.loads(results.read_bytes())
    raw = osm.read_bytes()
    assert sha256(raw).hexdigest() == evidence["static_osm"]["sha256"]
    graph, streets = load_pedestrian_graph(raw)
    assert graph.version == evidence["static_osm"]["graph_version"]
    scenarios = evidence["controlled_routes"]
    background, ink, walk, restricted = "#f7f5ed", "#1b332f", "#007469", "#a74d2c"
    fig, axes = plt.subplots(1, 2, figsize=(9.4, 6.4), sharex=True, sharey=True, facecolor=background)
    fig.subplots_adjust(left=0.065, right=0.935, bottom=0.17, top=0.78, wspace=0.13)
    fig.text(0.065, 0.935, "Quincy Street sidewalk routing", color=ink, fontsize=20, weight="bold")
    fig.text(0.065, 0.89, "Cambridge Street to Kirkland Street · matched origin and destination",
             color="#495b51", fontsize=10.7)

    direct = np.asarray(scenarios["mapped_baseline"]["geometry_utm19"])
    detour = np.asarray(scenarios["west_side_controlled_mask"]["geometry_utm19"])
    all_points = np.vstack((direct, detour))
    lower, upper = all_points.min(axis=0) - (27, 17), all_points.max(axis=0) + (27, 18)
    west = np.asarray([graph.positions[node] for node in graph.ways[WEST_SIDE]["nodes"]])
    sidewalk = [[graph.positions[node] for node in way["nodes"]] for way in graph.ways.values()]
    roads = [np.column_stack(PROJECT.transform(*np.asarray(street["coordinates"]).T)) for street in streets]
    for ax, label, path, is_closed in zip(
        axes, ("Mapped baseline", "Controlled west segment closure"), (direct, detour), (False, True), strict=True
    ):
        ax.set_facecolor(background)
        ax.add_collection(LineCollection(roads, colors="#e1d9c6", linewidths=2.5, zorder=0))
        ax.add_collection(LineCollection(sidewalk, colors="#aebdb4", linewidths=0.95, zorder=1))
        if is_closed:
            ax.plot(*west.T, color=restricted, ls=(0, (3, 1.7)), lw=2.6, zorder=3)
        ax.plot(*path.T, color=background, lw=6.4, solid_capstyle="round", zorder=4)
        ax.plot(*path.T, color=walk, lw=3.5, solid_capstyle="round", zorder=5)
        ax.scatter(*direct[[0, -1]].T, c=ink, s=35, edgecolors=background, linewidths=0.8, zorder=6)
        ax.annotate("Kirkland St", direct[0], xytext=(-8, 10), textcoords="offset points", ha="right",
                    fontsize=8.7, color=ink)
        ax.annotate("Cambridge St", direct[-1], xytext=(-9, -8), textcoords="offset points", ha="right",
                    fontsize=8.7, color=ink)
        scale_x = lower[0] + 4
        scale_y = lower[1] + 3
        ax.plot([scale_x, scale_x + 20], [scale_y, scale_y], color=ink, lw=1.6)
        ax.text(scale_x + 10, scale_y + 1.6, "20 m", ha="center", color=ink, fontsize=8.2)
        ax.set(xlim=(lower[0], upper[0]), ylim=(lower[1], upper[1]), aspect="equal")
        ax.set_axis_off()
        case = scenarios["west_side_controlled_mask"] if is_closed else scenarios["mapped_baseline"]
        left = ax.get_position().x0
        fig.text(left, 0.835, label, color=ink, fontsize=10.4, weight="bold")
        fig.text(left, 0.801, f"{case['distance_m']:.2f} m", color=ink, fontsize=10.1)

    fig.legend(handles=[
        Line2D([0], [0], lw=3.5, color=walk, label="Computed walking path"),
        Line2D([0], [0], lw=2.6, color=restricted, ls=(0, (3, 1.7)), label="Tested sidewalk segment"),
        Line2D([0], [0], marker="o", markersize=5, color="none", markerfacecolor=ink, label="Shared endpoints"),
    ], ncols=3, loc="lower center", bbox_to_anchor=(0.5, 0.115), frameon=False, fontsize=9.1)
    fig.text(0.065, 0.071, "The historical notice gives no side or exact time. The mask is a controlled input.",
             color="#495b51", fontsize=8.7)
    fig.text(0.065, 0.043, "Static routing evidence · © OpenStreetMap contributors (ODbL)", color="#495b51", fontsize=8.3)
    fig.savefig(output, dpi=300, facecolor=background)
    plt.close(fig)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("results", "osm", "output"):
        cli.add_argument(name, type=Path)
    draw(**vars(cli.parse_args()))
