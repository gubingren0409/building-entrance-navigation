"""Draw measured browser requests and the legal route over the replay frames."""
import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt


def draw(folder):
    arms = {mode: json.loads((folder / f"browser_{mode}.json").read_bytes())["replays"]
            for mode in ("baseline", "candidate")}
    keys = ("first_delivery", "duplicate", "after_end_recheck")
    paper, ink, grey, teal = "#f7f6ed", "#234139", "#7a8174", "#267365"
    figure, panels = plt.subplots(1, 2, figsize=(11, 4.8), facecolor=paper,
                                  gridspec_kw={"width_ratios": [1.1, 1]})
    figure.subplots_adjust(left=.09, right=.965, top=.72, bottom=.25, wspace=.33)
    figure.text(.07, .90, "Two official pages, one active crossing closure", fontsize=22, weight="bold", color=ink)
    figure.text(.07, .82, "Brattle Street · historical HTML replay in both delivery orders", fontsize=12, color=ink)
    requests, distance = panels
    for panel in panels:
        panel.set_facecolor(paper)
        panel.spines[:].set_visible(False)
        panel.tick_params(length=0, colors=ink)
        panel.grid(axis="y", color="#d4ddcf", zorder=1)
    positions = (0, 1, 2)
    for arm, offset, color, label in (("baseline", -.2, grey, "Previous revision"), ("candidate", .2, teal, "Match active restrictions")):
        counts = [sum(len(replay[key]["plans"]) for replay in arms[arm]) for key in keys]
        requests.bar([x+offset for x in positions], counts, width=.34, color=color, label=label, zorder=3)
        for x, count in zip(positions, counts, strict=True):
            requests.text(x+offset, count+.075, str(count), ha="center", color=ink, fontsize=10)
    requests.set_xticks(positions, ("First\nnotice", "Same closure\non second page", "End-window\nreread"))
    requests.set(ylim=(0, 2.65), yticks=(0, 1, 2))
    requests.set_title("Browser route requests", loc="left", fontsize=13, color=ink)
    requests.legend(loc="upper center", bbox_to_anchor=(.5, -.22), frameon=False, ncol=2, labelcolor=ink, fontsize=8.5)

    series = arms["candidate"][0]
    detour = series["first_delivery"]["plans"][0]["distance_m"]
    meters = [series["before"]["distance_m"], detour, detour, series["after_end_recheck"]["plans"][0]["distance_m"]]
    distance.step(range(4), meters, where="post", color=teal, lw=2.4, marker="o", zorder=3)
    for x, value in enumerate(meters):
        final_frame = x == len(meters) - 1
        distance.annotate(f"{value:.1f} m", (x, value), xytext=(-8 if final_frame else 0, 9), textcoords="offset points",
                          color=ink, ha="right" if final_frame else "center", fontsize=10)
    distance.set_xticks(range(4), ("Before", "First\nnotice", "Second\npage", "After\nreread"))
    distance.set(ylim=(268, 395), yticks=(280, 320, 360))
    distance.set_title("Distance to the same Widener entrance", loc="left", fontsize=13, color=ink)
    figure.text(.07, .045, "Two paired browser replays · actual city HTML · controlled clock, delivery and access", fontsize=9, color=ink)
    for suffix in ("png", "pdf"):
        figure.savefig(folder / f"duplicate_notice_requests.{suffix}", dpi=220)
    plt.close(figure)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser_evidence", type=Path)
    draw(parser.parse_args().browser_evidence)
