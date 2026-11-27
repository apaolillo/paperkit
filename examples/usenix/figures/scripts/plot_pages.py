"""Plot the page budget per section as a horizontal bar chart.

Usage: plot_pages.py DATA.csv OUT.pdf [--width INCHES] [--height INCHES]

The PDF depends on the data and on nothing else: the dates come from
SOURCE_DATE_EPOCH, which paperkit sets from [build] source_date_epoch, and
the metadata names no tool or version.
"""

import argparse
import csv
import datetime
import os

import matplotlib

matplotlib.use("Agg")
# TrueType (42) instead of the default Type 3: Type 3 fonts are what
# camera-ready checks reject, and paperkit's font check reports them.
matplotlib.rcParams["pdf.fonttype"] = 42
matplotlib.rcParams["font.size"] = 8

import matplotlib.pyplot as plt  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("csv")
    parser.add_argument("out")
    parser.add_argument("--width", type=float, default=3.3, help="inches")
    parser.add_argument("--height", type=float, default=1.8, help="inches")
    args = parser.parse_args()

    with open(args.csv, newline="") as handle:
        rows = list(csv.DictReader(handle))
    sections = [row["section"] for row in rows]
    pages = [float(row["pages"]) for row in rows]

    fig, ax = plt.subplots(figsize=(args.width, args.height))
    ax.barh(sections, pages, color="#4c72b0")
    ax.invert_yaxis()
    ax.set_xlabel("Pages")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()

    date = datetime.datetime.fromtimestamp(
        int(os.environ["SOURCE_DATE_EPOCH"]), datetime.timezone.utc
    )
    fig.savefig(
        args.out,
        metadata={"Creator": None, "Producer": None, "CreationDate": date, "ModDate": date},
    )
    print(f"{args.out}: {sum(pages):g} pages in {len(sections)} sections")


if __name__ == "__main__":
    main()
