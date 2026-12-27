"""Draw the saved Fresh Pond path comparison on current OSM geometry."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection

from harvard_graph import PROJECT
from harvard_kingsley_exception_replay import load_review


def render(review, replay, raw, output):
    if sha256(raw).hexdigest() != review["current_osm_receipt"]["sha256"]:
        raise ValueError("The map context differs from the reviewed OSM snapshot")
    elements = json.loads(raw)["elements"]
    xy = {row["id"]: PROJECT.transform(row["lon"], row["lat"]) for row in elements if row["type"] == "node"}
    pond, = (row for row in elements if row["type"] == "way" and row["id"] == 27394613)
    water = [xy[node] for node in pond["nodes"]]
    result = replay["results"]["astar_reuse"]
    upper, lower = (result[key]["geometry"] for key in ("base", "per_claim_exception"))
    xs, ys = zip(*upper, *lower)
    left, right, bottom, top = min(xs)-35, max(xs)+38, min(ys)-30, max(ys)+35
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "Noto Sans CJK SC", "DejaVu Sans"]
    fig, panels = plt.subplots(1, 2, figsize=(10.8, 6.4), facecolor="#f7f9fc")
    fig.subplots_adjust(left=.08, right=.95, bottom=.14, top=.80, wspace=.20)
    for ax, active, label, tint in zip(panels, (upper, lower), ("未应用封闭 · 园内通路", "保留具名例外 · 沿岸步道"),
                                        ("#246da4", "#117e72"), strict=True):
        ax.set_facecolor("#e6eee2")
        ax.add_collection(PolyCollection([water], facecolors="#d4e9f5", edgecolors="#abccde", linewidths=.65))
        for route in (upper, lower):
            ax.plot(*zip(*route), color="#a6acaa", linewidth=1.3, zorder=2)
        ax.plot(*zip(*active), color="white", lw=5.4, solid_joinstyle="round", zorder=3)
        ax.plot(*zip(*active), color=tint, lw=3.25, solid_joinstyle="round", zorder=4)
        for p, text, shift in ((upper[0], "南侧岔口", (10, -14)), (upper[-1], "北侧岔口", (-64, 9))):
            ax.scatter(*p, color="#284860", s=23, edgecolors="white", linewidths=.8, zorder=5)
            ax.annotate(text, p, xytext=shift, textcoords="offset points", fontsize=9, color="#29424f",
                        bbox={"boxstyle": "round,pad=.25", "fc": "white", "ec": "none", "alpha": .94})
        if active is lower:
            u, v = review["controlled_upper_path_block_both_directions"][0]
            a, b = xy[u], xy[v]
            ax.scatter((a[0]+b[0])/2, (a[1]+b[1])/2, marker="x", color="#a73644", s=65, linewidth=2, zorder=5)
        ax.text(left+12,bottom+15,"50 m", fontsize=8,color="#456173")
        ax.plot([left+12,left+62],[bottom+10,bottom+10],color="#456173", linewidth=1.5)
        ax.set(xlim=(left,right), ylim=(bottom,top), aspect="equal", xticks=[], yticks=[])
        for side in ax.spines.values():
            side.set_color("#cddbe7")
        distance = result["base" if active is upper else "per_claim_exception"]["meters"]
        ax.set_title(f"{label}  {distance:.2f} m", color=tint, fontsize=11, loc="left", weight="bold", pad=9)
    fig.text(.083,.922,"Kingsley Park · 区域封闭中的步道例外", fontsize=17, weight="bold", color="#162f43")
    fig.text(.083,.868,"2014 市政通告说明沿岸例外。路线按现行地图及受控时钟复算。", fontsize=10, color="#456173")
    fig.text(.083,.067,"该地图仅对比核证的两条步行走廊。× 表示实验中的内侧限制。", fontsize=9, color="#456173")
    fig.text(.083,.037,"© OpenStreetMap contributors · ODbL 1.0", fontsize=8, color="#456173")
    output.mkdir(parents=True, exist_ok=True)
    for extension in ("png", "pdf"):
        fig.savefig(output / f"kingsley_path_exception.{extension}", dpi=260, facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("review", "replay", "osm", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    render(load_review(args.review), json.loads(args.replay.read_bytes()), args.osm.read_bytes(), args.output)
