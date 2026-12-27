"""Draw the two verified preview route endings from the browser receipt."""
import argparse
import json
from pathlib import Path

from matplotlib import pyplot as plt
from shapely.geometry import LineString, box

from harvard_eliot_corridor_probe import load_snapshot
from harvard_memorial_coverage_trial import backdrop


def draw(snapshot, receipt, target):
    data = json.loads(receipt.read_bytes())
    browser = data["browser"]
    south, north = browser["open"], browser["south_announced"]
    if south["door"]["node"] != 1727 or north["door"]["node"] != 8723387673:
        raise ValueError("Expected the measured switch from the south to north entrance")
    if south["route"][0] != north["route"][0]:
        raise ValueError("Routes must share the experiment origin")
    _, _, ways, positions = load_snapshot(snapshot)
    common_count = 0
    for a, b in zip(south["route"], north["route"]):
        if a != b:
            break
        common_count += 1
    assert common_count >= 2
    shared = LineString(south["route"][max(0, common_count - 5):common_count])
    split_s = LineString(south["route"][common_count-1:])
    split_n = LineString(north["route"][common_count-1:])
    west, bottom, east, top = split_s.union(split_n).union(shared).bounds
    fig, ax = plt.subplots(figsize=(8.6, 5.3), layout="constrained")
    backdrop(ax, box(west-26, bottom-32, east+40, top+34), ways, positions)
    for trace, color, label in (
        (shared, "#516d71", "Shared approach through Morgan Gate"),
        (split_s, "#0b7769", "South automatic entrance"),
        (split_n, "#a1472d", "North main entrance · stairs"),
    ):
        ax.plot(*trace.xy, color="white", linewidth=5.8)
        ax.plot(*trace.xy, color=color, label=label, linewidth=3.5)
    ax.scatter(*split_s.coords[-1], color="#0b7769", edgecolors="white", zorder=5)
    ax.scatter(*split_n.coords[-1], color="#a1472d", edgecolors="white", zorder=5)
    ax.annotate("South door approach", split_s.coords[-1], xytext=(12,-6), textcoords="offset points",
                color="#0b7769", fontsize=9)
    ax.annotate("North door", split_n.coords[-1], xytext=(12,-6), textcoords="offset points",
                color="#a1472d", fontsize=9)
    ax.set_title("Widener Library · entrance switch from the same river-side start", fontsize=13, loc="left")
    ax.text(.012,.02,"Controlled closure and library hours · © OpenStreetMap contributors · ODbL",
            transform=ax.transAxes, fontsize=7, color="#566759")
    ax.legend(loc="upper right", frameon=False, fontsize=8)
    target.parent.mkdir(parents=True, exist_ok=True)
    for suffix in (".png", ".pdf"):
        fig.savefig(target.with_suffix(suffix), dpi=260)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "receipt", "target"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    draw(args.snapshot, args.receipt, args.target)
