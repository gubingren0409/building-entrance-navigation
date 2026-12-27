"""Draw the independently scored Cambridge PDF extraction ablation."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.ticker import PercentFormatter


METRICS = (
    ("Complete primary claim text", "complete_primary_evidence", "expected_pedestrian_updates"),
    ("Complete timing text", "complete_literal_time_qualifier", "time_qualifier_denominator"),
    ("Exact facility type", "exact_facility", "expected_pedestrian_updates"),
    ("Exact road name", "exact_explicit_road", "explicit_road_denominator"),
    ("Structured timing", "structured_time_non_unknown", "time_qualifier_denominator"),
)


def draw(scores, output):
    totals = json.loads(scores.read_bytes())["totals"]
    paper, ink = "#f8f7ef", "#234139"
    fig, ax = plt.subplots(figsize=(10.1, 5.1), facecolor=paper)
    fig.subplots_adjust(left=.28, right=.92, top=.71, bottom=.21)
    ax.set_facecolor(paper)
    for key, label, color, shift in (("same_rules_line", "Single printed line", "#8f9a86", -.14),
                                     ("same_rules_row", "Reconstructed project row", "#287466", .14)):
        rows = totals[key]
        positions = [i + shift for i in range(len(METRICS))]
        fractions = [(rows.get(value, 0), rows[denom]) for _, value, denom in METRICS]
        widths = [hits / eligible for hits, eligible in fractions]
        ax.barh(positions, widths, height=.23, color=color, label=label, zorder=2)
        for y, width, (hits, eligible) in zip(positions, widths, fractions, strict=True):
            ax.text(width + .016, y, f"{hits}/{eligible}", va="center", fontsize=10, color=ink)
    ax.set(yticks=range(len(METRICS)), yticklabels=[m[0] for m in METRICS], xlim=(0, 1.11))
    ax.set_xticks((0, .25, .5, .75, 1))
    ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.invert_yaxis()
    ax.spines[:].set_visible(False)
    ax.tick_params(axis="both", length=0, colors=ink, labelsize=10)
    ax.grid(axis="x", alpha=.22, zorder=0)
    fig.text(.055, .9, "Project rows preserve more of the source evidence", color=ink, fontsize=20, weight="bold")
    fig.text(.055, .82, "Same rules on four held-out Cambridge construction PDFs", color=ink, fontsize=12)
    fig.legend(*ax.get_legend_handles_labels(), loc="lower left", bbox_to_anchor=(.044, .095),
               frameon=False, ncol=2, fontsize=10, labelcolor=ink)
    groups = totals["same_rules_row"]["incident_groups_with_project_action_mode"]
    claims = totals["same_rules_row"]["expected_pedestrian_updates"]
    fig.text(.055, .056, f"Independent review covered {claims} pedestrian claims across {groups} incident groups.",
             color=ink, fontsize=9)
    for suffix in ("png", "pdf"):
        fig.savefig(output.with_suffix(f".{suffix}"), dpi=220)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scores", type=Path)
    parser.add_argument("output", type=Path)
    arguments = parser.parse_args()
    draw(arguments.scores, arguments.output)
