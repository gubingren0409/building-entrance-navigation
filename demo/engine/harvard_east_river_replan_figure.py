"""Map the before and during views from the verified browser test."""
import argparse
import json
from pathlib import Path

from matplotlib import pyplot as plt
from shapely.geometry import LineString, box

from harvard_eliot_corridor_probe import load_snapshot
from harvard_memorial_coverage_trial import backdrop


def draw(snapshot, receipt, target):
    _, _, ways, xy = load_snapshot(snapshot)
    data = json.loads(receipt.read_bytes())
    states = data["browser"]
    before = states["before_announcement"]
    active = states["active_cut"]
    after = states["ended_with_same_version_check"]
    if before["route"] != after["route"] or active["route"] is not None:
        raise ValueError("The figure requires a confirmed browser recovery and refusal")
    route = LineString(before["route"])
    crossing = LineString([xy[i] for i in ways[data["physical_crossing"]]["nodes"]])
    start, gate = route.coords[0], route.coords[-1]
    west, south, east, north = route.bounds
    extent = box(west - 45, south - 45, east + 35, north + 50)
    fig, axes = plt.subplots(1, 2, figsize=(11, 5.8), layout="constrained")
    for pane in axes:
        backdrop(pane, extent, ways, xy)
        pane.scatter(*start, color="#206bbc", s=32, edgecolors="white", linewidth=.8, zorder=4)
        pane.annotate("River-side start", start, xytext=(0, 12), textcoords="offset points", fontsize=8,
                      color="#315775")
        pane.scatter(*gate, color="#34554a", s=28, edgecolors="white", linewidth=.8, zorder=4)
        pane.annotate("Morgan Gate", gate, xytext=(-32, 11), textcoords="offset points",
                      fontsize=8, color="#34554a")
        pane.text(.016, .018, "© OpenStreetMap contributors · ODbL", transform=pane.transAxes,
                  color="#55665c", fontsize=7)
    axes[0].plot(*route.xy, color="white", linewidth=4.5, zorder=2)
    axes[0].plot(*route.xy, color="#00705d", linewidth=2.6, zorder=3)
    axes[0].set_title(f"Before the test closure · {before['distance_m']:,.0f} m", fontsize=13, loc="left")
    axes[1].plot(*crossing.xy, color="white", linewidth=6, zorder=2)
    axes[1].plot(*crossing.xy, color="#a2482d", linewidth=4, linestyle=(0, (2, 1)), zorder=3)
    mid = crossing.interpolate(.5, normalized=True)
    axes[1].annotate("Controlled crossing closure", (mid.x, mid.y), xytext=(-145, 22),
                     textcoords="offset points", fontsize=8, color="#8d3e2b",
                     arrowprops={"arrowstyle": "-", "color": "#8d3e2b", "linewidth": .7})
    axes[1].set_title("During the test closure · no route", fontsize=13, loc="left")
    fig.suptitle("Memorial Drive · the route stops when the connection is cut", fontsize=15, x=.037, ha="left")
    target.parent.mkdir(parents=True, exist_ok=True)
    for ext in (".png", ".pdf"):
        fig.savefig(target.with_suffix(ext), dpi=260)
    plt.close(fig)


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "receipt", "target"):
        args.add_argument(name, type=Path)
    options = args.parse_args()
    draw(options.snapshot, options.receipt, options.target)
