"""Draw project extraction and copied-closure replication ablations."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.colors import LinearSegmentedColormap


ARMS = (("baseline", "Frozen baseline"), ("project_boundaries", "Project boundaries"),
        ("closure_continuation", "Closure continuation"), ("combined", "Both changes"))
METRICS = (("Detected\nproject rows", "detected_project_rows", "expected_project_rows"),
           ("Clean target\nboundaries", "boundary_clean_row", "boundary_row_denominator"),
           ("Action and\nspatial fields", "strict_spatial", "expected_pedestrian_claims"),
           ("Repeated\nshort closure", "supported_continuation", "continuation_denominator"),
           ("Structured\nschedule", "full_structured_schedule", "timed_denominator"))


def draw(scores, output):
    totals = json.loads(scores.read_bytes())["totals"]
    fractions = [[(totals[arm].get(metric, 0), totals[arm][denominator]) for _, metric, denominator in METRICS]
                 for arm, _ in ARMS]
    normalized = [[hits / eligible if eligible else 0 for hits, eligible in row] for row in fractions]
    paper, ink = "#f8f7ef", "#234139"
    fig, ax = plt.subplots(figsize=(11.2, 4.7), facecolor=paper)
    fig.subplots_adjust(left=.205, right=.947, top=.76, bottom=.25)
    shades = LinearSegmentedColormap.from_list("evidence_green", ("#eeece0", "#287466"))
    ax.imshow(normalized, vmin=0, vmax=1, cmap=shades, aspect="auto")
    ax.set_xticks(range(len(METRICS)), [caption for caption, _, _ in METRICS])
    ax.set_yticks(range(len(ARMS)), [caption for _, caption in ARMS])
    ax.spines[:].set_visible(False)
    ax.tick_params(axis="both", length=0, colors=ink, labelsize=11, pad=10)
    for y, row in enumerate(fractions):
        for x, (hits, eligible) in enumerate(row):
            ax.text(x, y, f"{hits}/{eligible}", color="white" if normalized[y][x] >= .55 else ink,
                    fontsize=15, weight="bold", ha="center", va="center")
    for x in range(len(METRICS) - 1):
        ax.axvline(x + .5, color=paper)
    for y in range(len(ARMS) - 1):
        ax.axhline(y + .5, color=paper)
    fig.text(.055, .9, "One repeated closure recovered. Boundary gaps remain.", color=ink, fontsize=20, weight="bold")
    fig.text(.055, .821, "Four Cambridge PDFs with frozen reference labels · one 2026 document fails to parse", color=ink, fontsize=11)
    fig.text(.055, .063, "The added claim repeats the same Gund Hall incident. Verify exact mode and time separately.",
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
