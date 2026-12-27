"""Plot the independently scored location and time ablations."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.colors import LinearSegmentedColormap


METRICS = (
    ("Affected\nfacility", "facility", "expected_pedestrian_claims"),
    ("Named affected\nroad", "explicit_road", "explicit_road_denominator"),
    ("Detour\ndestination", "detour_destination", "detour_denominator"),
    ("Structured\ntime", "complete_known_schedule", "timed_denominator"),
    ("All required\nfields", "strict_all_fields", "expected_pedestrian_claims"),
)
ARMS = (("baseline", "Frozen baseline"), ("facility_link", "Facility linkage"),
        ("time_attachment", "Time attachment"), ("combined", "Both changes"))


def draw(scores, output):
    totals = json.loads(scores.read_bytes())["totals"]
    fractions = [[(totals[arm].get(hits, 0), totals[arm][denominator]) for _, hits, denominator in METRICS]
                 for arm, _ in ARMS]
    shares = [[hits / count if count else 0 for hits, count in row] for row in fractions]
    paper, ink = "#f8f7ef", "#234139"
    fig, ax = plt.subplots(figsize=(11.6, 4.8), facecolor=paper)
    fig.subplots_adjust(left=.20, right=.94, top=.76, bottom=.25)
    palette = LinearSegmentedColormap.from_list("green", ("#eeece0", "#287466"))
    ax.imshow(shares, vmin=0, vmax=1, cmap=palette, aspect="auto")
    ax.set_xticks(range(len(METRICS)), [title for title, _, _ in METRICS])
    ax.set_yticks(range(len(ARMS)), [title for _, title in ARMS])
    ax.tick_params(length=0, colors=ink, labelsize=11, pad=11)
    ax.spines[:].set_visible(False)
    for y, row in enumerate(fractions):
        for x, (hits, count) in enumerate(row):
            ax.text(x, y, f"{hits}/{count}", ha="center", va="center", fontsize=15, weight="bold",
                    color="white" if shares[y][x] >= .55 else ink)
    for x in range(len(METRICS) - 1):
        ax.axvline(x + .5, color=paper)
    for y in range(len(ARMS) - 1):
        ax.axhline(y + .5, color=paper)
    total = totals["baseline"]["expected_pedestrian_claims"]
    fig.text(.056, .905, "Cross-sentence linkage resolves more affected facilities", color=ink, fontsize=20, weight="bold")
    fig.text(.056, .827, f"Four held-out Cambridge PDFs · {total} pedestrian claims · same frozen candidate set", color=ink, fontsize=11)
    fig.text(.056, .065, "Counts are correct / eligible. The timing change did not recover either complete schedule.",
             color=ink, fontsize=10)
    for suffix in ("png", "pdf"):
        fig.savefig(output.with_suffix(f".{suffix}"), dpi=220)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scores", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    draw(args.scores, args.output)
