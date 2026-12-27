"""Plot measured capture costs for the two official HTML storage alternatives."""
import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt


def draw(root):
    runs = [json.loads((root / directory / "paired_archive_trial.json").read_bytes())
            for directory in ("paired_final", "paired_release_raw")]
    paper, ink, neutral, archived = "#f7f6ed", "#234139", "#7a8174", "#267365"
    figure, (times, sizes) = plt.subplots(1, 2, figsize=(11, 4.7), facecolor=paper,
                                         gridspec_kw={"width_ratios": [1.2, 1]})
    figure.subplots_adjust(left=.145, right=.96, top=.72, bottom=.25, wspace=.45)
    figure.text(.06, .89, "The cost of saving official responses", fontsize=22, weight="bold", color=ink)
    figure.text(.06, .805, "First read with a qualifying window, including fetch replay, parsing and commit", fontsize=11, color=ink)
    labels = ("Compression trial", "Original bytes")
    for axes in (times, sizes):
        axes.set_facecolor(paper)
        axes.spines[:].set_visible(False)
        axes.tick_params(length=0, colors=ink)
        axes.grid(axis="x", color="#d4ddcf", zorder=1)
        axes.set_yticks(range(2), labels)
        axes.invert_yaxis()
    maximum = 0
    for arm, offset, color, label in (("without_archive", -.19, neutral, "No raw capture"),
                                      ("with_archive", .19, archived, "Capture enabled")):
        ms = [trial["paired_refresh_p50_seconds"][arm]["before_window"] * 1000 for trial in runs]
        maximum = max(*ms, maximum)
        times.barh([i + offset for i in range(2)], ms, height=.32, color=color, zorder=3, label=label)
        for i, value in enumerate(ms):
            times.text(value + 13, i + offset, str(round(value)), va="center", color=ink, fontsize=9)
    times.set_xlim(0, maximum * 1.17)
    times.set_title("Paired refresh median", loc="left", color=ink, fontsize=13)
    times.set_xlabel("Milliseconds", color=ink)
    times.legend(loc="upper center", bbox_to_anchor=(.53, -.28), frameon=False, labelcolor=ink, fontsize=8.5, ncol=2)

    extra = [(trial["pairs"][0]["with_archive"]["sqlite_bytes"] - trial["pairs"][0]["without_archive"]["sqlite_bytes"]) / 1_000_000
             for trial in runs]
    sizes.barh(range(2), extra, height=.45, color=archived, zorder=3)
    for i, value in enumerate(extra):
        sizes.text(value + .12, i, f"{value:.2f}", va="center", color=ink, fontsize=9)
    sizes.set_xlim(0, max(extra) * 1.22)
    sizes.set_title("Added SQLite footprint", loc="left", color=ink, fontsize=13)
    sizes.set_xlabel("MB for six receipts and two bodies", color=ink)
    figure.text(.06, .045, "Six matched trials per storage method · official archived HTML · controlled delivery and clock",
                fontsize=9, color=ink)
    for suffix in ("png", "pdf"):
        figure.savefig(root / f"publisher_archive_cost.{suffix}", dpi=220)
    plt.close(figure)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("replay", type=Path)
    draw(cli.parse_args().replay)
