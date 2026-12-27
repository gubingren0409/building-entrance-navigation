"""Render the frozen Cambridge minutes ablation with its false-positive tradeoff."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.colors import LinearSegmentedColormap


ARMS = (("baseline", "Frozen baseline"), ("modern_layout", "Modern layout"),
        ("mode_scope", "Mode attribution"), ("combined", "Both changes"))


def draw(scores, output):
    data = json.loads(scores.read_bytes())
    totals = data["totals"]
    documents = len(data["documents"])
    counts = [[(documents - row["parse_error_documents"], documents),
               (row["clean_project_rows"], row["expected_project_rows"]),
               (row["exact_institution_notes"], row["expected_institution_notes"]),
               (row["exact_reported_modes"], row["expected_pedestrian_claims"]),
               (row["foot_false_positive_on_negative_row"], row["negative_project_rows"])]
              for row in (totals[key] for key, _ in ARMS)]
    colors = [[hits / denominator for hits, denominator in row[:-1]] + [0] for row in counts]
    paper, ink = "#f8f7ef", "#234139"
    fig, ax = plt.subplots(figsize=(11.4, 4.75), facecolor=paper)
    fig.subplots_adjust(left=.192, right=.952, top=.76, bottom=.255)
    green = LinearSegmentedColormap.from_list("evidence_green", ("#eeece0", "#287466"))
    ax.imshow(colors, vmin=0, vmax=1, cmap=green, aspect="auto")
    ax.set_xticks(range(5), ("PDFs\nread", "Clean project\nrows", "Institution\nnotes", "Exact modes on\nfoot claims", "False foot\nflags ↓"))
    ax.set_yticks(range(len(ARMS)), [label for _, label in ARMS])
    ax.tick_params(axis="both", length=0, colors=ink, labelsize=11, pad=10)
    ax.spines[:].set_visible(False)
    for y, row in enumerate(counts):
        for x, (hits, denominator) in enumerate(row):
            if x == 4 and hits:
                ax.add_patch(plt.Rectangle((x - .5, y - .5), 1, 1, color="#f2c5a7", zorder=1))
            ax.text(x, y, f"{hits}/{denominator}", ha="center", va="center", fontsize=15, weight="bold",
                    color="white" if colors[y][x] >= .55 else ink, zorder=3)
    for x in range(4):
        ax.axvline(x + .5, color=paper, zorder=2)
    for y in range(len(ARMS) - 1):
        ax.axhline(y + .5, color=paper, zorder=2)
    fig.text(.054, .9, "New layouts improve coverage and expose a mode error", color=ink, fontsize=20, weight="bold")
    fig.text(.054, .82, "Four held-out 2026 Cambridge reports · baseline parse failures counted", color=ink, fontsize=11)
    fig.text(.054, .058, "The exposed vehicle detour needed review. Its retrospective correction is outside this blind score.",
             color=ink, fontsize=10)
    for suffix in ("png", "pdf"):
        fig.savefig(output.with_suffix(f".{suffix}"), dpi=220)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scores", type=Path)
    parser.add_argument("output", type=Path)
    arguments = parser.parse_args()
    draw(arguments.scores, arguments.output)
