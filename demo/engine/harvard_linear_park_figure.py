"""Draw the measured crossing comparison from the independent GIS receipt."""

import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
import numpy as np

from harvard_graph import PROJECT


def project(lonlat):
    coords = np.asarray(lonlat)
    return np.column_stack(PROJECT.transform(coords[:, 0], coords[:, 1]))


def draw(receipt, centerlines, output):
    mode = json.loads(receipt.read_bytes())["massachusetts_avenue_mode_control"]
    cycle = mode["bicycle_only"]
    foot = mode["pedestrian_alternate"]
    bike_line = project(cycle["geometry"]["coordinates"])
    foot_line = project(foot["geometry"]["coordinates"])
    assert np.array_equal(bike_line[[0, -1]], foot_line[[0, -1]])

    features = json.loads(centerlines.read_bytes())["features"]
    source_coords = np.asarray(cycle["geometry"]["coordinates"])
    lower, upper = source_coords.min(axis=0) - 0.001, source_coords.max(axis=0) + 0.001
    groups = {"SIDEWALK": [], "PFOOTPATH-CL": [], "CWALK-CL": []}
    for feature in features:
        geometry = feature["geometry"]
        kind = feature["properties"].get("TYPE")
        if geometry["type"] != "LineString" or kind not in groups:
            continue
        coords = np.asarray(geometry["coordinates"])[:, :2]
        if np.any(coords.max(axis=0) < lower) or np.any(coords.min(axis=0) > upper):
            continue
        groups[kind].append(project(coords))

    background, ink, teal, clay = "#f7f5ed", "#19322e", "#00766d", "#a44e29"
    fig, ax = plt.subplots(figsize=(8.4, 5.1), facecolor=background)
    ax.set_facecolor(background)
    fig.subplots_adjust(left=0.075, right=0.925, bottom=0.19, top=0.81)
    for kind, paths in groups.items():
        color = "#aebcb6" if kind == "CWALK-CL" else "#d0d7cb"
        ax.add_collection(LineCollection(paths, colors=color, linewidths=1.65, zorder=1))
    ax.plot(*bike_line.T, color=clay, lw=2.7, ls=(0, (4.2, 2.1)), zorder=4)
    ax.plot(*foot_line.T, color=background, lw=6, zorder=5, solid_capstyle="round", solid_joinstyle="round")
    ax.plot(*foot_line.T, color=teal, lw=3.4, zorder=6, solid_capstyle="round", solid_joinstyle="round")
    endpoints = bike_line[[0, -1]]
    ax.scatter(*endpoints.T, c=ink, s=49, edgecolors=background, linewidths=1.1, zorder=7)
    low, high = np.vstack((bike_line, foot_line)).min(axis=0), np.vstack((bike_line, foot_line)).max(axis=0)
    cx, cy = (low + high) / 2
    ax.set(xlim=(cx - 36, cx + 36), ylim=(cy - 16, cy + 16), aspect="equal")
    ax.set_axis_off()
    ax.annotate("N", xy=(cx + 31, cy + 13), xytext=(cx + 31, cy + 4), ha="center",
                arrowprops={"arrowstyle": "-|>", "color": ink, "lw": 1.2},
                color=ink, fontsize=8, weight="bold")
    ax.plot([cx - 32, cx - 22], [cy - 13, cy - 13], color=ink, lw=1.8)
    ax.text(cx - 27, cy - 11.9, "10 m", ha="center", va="bottom", color=ink, fontsize=8)
    fig.text(0.075, 0.91, "Massachusetts Avenue crossing access", color=ink, fontsize=19, weight="bold")
    fig.text(0.075, 0.855, "Linear Park reopening · static map comparison at shared endpoints",
             color="#4a5a52", fontsize=10.3)
    handles = [Line2D([0], [0], color=teal, lw=3.4, label=f"Mapped pedestrian crossing · {foot['length_m']:.2f} m"),
               Line2D([0], [0], color=clay, lw=2.7, ls=(0, (4.2, 2.1)),
                      label=f"Bicycle-only link · {cycle['length_m']:.2f} m"),
               Line2D([0], [0], marker="o", color="none", markerfacecolor=ink, markeredgecolor=ink,
                      markersize=5, label="Shared endpoints")]
    fig.legend(handles=handles, ncols=3, loc="lower center", bbox_to_anchor=(0.5, 0.115),
               frameon=False, fontsize=8.8, handlelength=2.2, columnspacing=1.65)
    fig.text(0.075, 0.067, "OSM access tags and Cambridge sidewalk centerlines · field access remains unverified",
             color="#4a5a52", fontsize=8)
    fig.text(0.075, 0.035, "© OpenStreetMap contributors (ODbL) · Cambridge GIS", color="#4a5a52", fontsize=8)
    fig.savefig(output, dpi=300, facecolor=background)
    plt.close(fig)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("receipt", "centerlines", "output"):
        cli.add_argument(name, type=Path)
    draw(**vars(cli.parse_args()))
