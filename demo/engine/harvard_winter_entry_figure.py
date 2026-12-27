"""Draw the compared Yard paths under the actual reviewed winter schedule."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D

from harvard_crosswalk_network import load_reviewed_graph
from harvard_jfk_extension import extend_jfk


PAPER = "#f7f6ed"
INK = "#203d35"
MORGAN = "#287465"
SOLOMON = "#a66a20"
RESTRICTED = "#913d32"


def draw(receipt, crosswalks, jfk, output):
    result = json.loads(receipt.read_bytes())
    routes = result["matched_fixed_gate_requests"]
    actual = result["actual_posted_schedule"]
    research = extend_jfk(load_reviewed_graph(crosswalks), jfk)
    marker = actual["gate_selection"]["policy_restriction"]["xy"]
    if actual["gate_names"] != ["Morgan Gate"] or result["physical_access_observed"]:
        raise ValueError("Unexpected evidence for the published winter comparison")
    all_points = [point for alt in routes.values() for point in alt["route"]] + [marker]
    xs, ys = zip(*all_points)
    fig, ax = plt.subplots(figsize=(8.9, 5.8))
    fig.patch.set_facecolor(PAPER)
    fig.subplots_adjust(left=.04, right=.96, top=.79, bottom=.19)
    ax.set_facecolor(PAPER)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(min(xs) - 48, max(xs) + 54)
    ax.set_ylim(min(ys) - 47, max(ys) + 44)
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_color("#d7ded4")

    roads, sidewalks = [], []
    for way in research.ways.values():
        nodes = way["nodes"]
        if len(nodes) < 2:
            continue
        tags = way.get("tags", {})
        points = [research.positions[node] for node in nodes]
        if len(points) >= 4 and nodes[0] == nodes[-1] and tags.get("building"):
            ax.fill(*zip(*points), facecolor="#ddd8c5", edgecolor="#c6c9b7", linewidth=.5, zorder=1)
        elif tags.get("highway") in {"footway", "path", "steps", "pedestrian", "cycleway"}:
            sidewalks.append(points)
        elif tags.get("highway"):
            roads.append(points)
    ax.add_collection(LineCollection(roads, colors="#dad8cb", lw=1.8, zorder=1))
    ax.add_collection(LineCollection(sidewalks, colors="#9db1a6", lw=.5, zorder=2))
    for key, color, style, name, offset in (
        ("solomon_gate", SOLOMON, "--", "Solomon Gate", (2, 15)),
        ("morgan_gate", MORGAN, "-", "Morgan Gate", (-34, 17)),
    ):
        route = routes[key]
        ax.plot(*zip(*route["route"]), color=color, lw=2.45, ls=style, zorder=4, solid_capstyle="round")
        tip = route["route"][-1]
        ax.scatter(*tip, s=38, c=color, edgecolors="white", lw=1, zorder=6)
        ax.annotate(f"{name}\n{route['distance_m']:.1f} m", tip, xytext=offset, textcoords="offset points",
                    color=color, fontsize=9, zorder=8, bbox={"fc": PAPER, "ec": "none", "alpha": .92, "pad": 2})
    ax.scatter(*marker, marker="x", s=55, c=RESTRICTED, lw=2, zorder=7)
    ax.annotate("Dexter Gate\nWinter entry restriction", marker, xytext=(18, 21), textcoords="offset points",
                color=RESTRICTED, fontsize=9, zorder=8, bbox={"fc": PAPER, "ec": "none", "alpha": .92, "pad": 2},
                arrowprops={"arrowstyle": "-", "color": RESTRICTED, "linewidth": .7})
    ax.scatter(*actual["start"], c="#2c64a3", edgecolors="white", linewidth=1, s=39, zorder=8)
    ax.annotate("Same sidewalk start", actual["start"], xytext=(34, -27), textcoords="offset points",
                color="#2c64a3", fontsize=8, zorder=8, arrowprops={"arrowstyle": "-", "color": "#2c64a3", "linewidth": .7})
    ax.text(.96, .86, "↑ N", transform=ax.transAxes, color=INK, fontsize=9, ha="right")
    pos = min(xs) - 36, min(ys) - 36
    ax.plot((pos[0], pos[0] + 25), (pos[1], pos[1]), color=INK, lw=1.15, zorder=8)
    ax.annotate("25 m", pos, xytext=(0, 2), textcoords="offset points", color=INK, fontsize=8, zorder=8)

    fig.text(.058, .91, "A verified entrance during winter access limits", color=INK, fontsize=19, weight="bold")
    fig.text(.058, .849, "Harvard Yard · same sidewalk start and reviewed public entry schedule", color="#51685d", fontsize=11)
    styles = [Line2D([0], [0], color=MORGAN, lw=2.4, label="Selected entrance"),
              Line2D([0], [0], color=SOLOMON, lw=2.4, ls="--", label="Other verified entrance"),
              Line2D([0], [0], color=RESTRICTED, marker="x", ls="None", label="Entry restriction")]
    fig.legend(handles=styles, ncol=3, loc="lower left", bbox_to_anchor=(.049, .113), frameon=False,
               labelcolor=INK, fontsize=9)
    fig.text(.058, .057, "Map © OpenStreetMap contributors, ODbL · Entry policy and gate data: Harvard University",
             fontsize=8.5, color="#51685d")
    for suffix in ("png", "pdf"):
        fig.savefig(output.with_suffix(f".{suffix}"), dpi=210, facecolor=PAPER)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("receipt", "crosswalks", "jfk", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    draw(args.receipt, args.crosswalks, args.jfk, args.output)
