# The USENIX example

A two-column paper in the shape of a USENIX submission, under the `usenix`
profile. It is the example for the page rule those calls state: a budget of
content pages that excludes the references and nothing else.

```
paper.tex          the paper: title block and the sections by name
content/           abstract, sections, acknowledgments
references.bib     the bibliography, in reading order
figures/scripts/   the plot script and the pinned requirements of its environment
figures/data/      the data it reads
figures/generated/ the figure it writes, committed
.paperkit.toml     how it is built and what it must satisfy
```

USENIX's style file is not in TeX Live, so the example is a plain two-column
article with the same geometry. A real submission drops `usenix2019_v3.sty`
next to `paper.tex` and loads it; the archive pattern `*.sty` picks it up.

## Try it

```bash
paperkit build                # in Docker; the first run builds the image
paperkit build --strict       # the same, exiting 1 on a warning or a page overrun
paperkit build --no-docker    # with the TeX Live installed on this machine
paperkit plot                 # regenerate the figure; nothing changes if the bytes are the same
paperkit plot --check         # compare a regeneration with the committed figure
```

## What it shows

- **The USENIX page rule.** `before_refs = 12` with
  `ack_counts_as_content = true`: the budget ends where the references
  start, a references section that starts mid-page counts that page, and the
  acknowledgments are content. The profile sets the second key; the file
  writes it out.
- **`--strict` for the last check.** A page overrun is advisory by default,
  so a draft that is a page over still builds. Before submission, or in CI,
  `--strict` makes it exit 1, along with any warning or skipped check.
- **A generated figure, byte for byte.** `[plots]` pins the CPython and
  every package, and lists the script with its arguments and its output.
  `paperkit plot` regenerates the figure in an environment baked into the
  image, so two authors get the same bytes instead of a binary conflict,
  and `[checks] plots = true` makes every build verify that the committed
  PDF is what the script produces. The script sets TrueType fonts, since
  matplotlib's default Type 3 is what the font check warns about, and
  dates the PDF from `SOURCE_DATE_EPOCH`. Change the data or a flag, run
  `paperkit plot`, commit the figure with the change.
- **A bibliography in reading order.** `bibtex_tidy.sort = false` keeps the
  entries as written while holding the file to one formatting.
- **An archive for the artifact.** Submission is a PDF, but the sources,
  the bibliography and the style file zip up for the artifact evaluation or
  the lab's records.

## Making it yours

Copy the directory, add the style file the call points to, rename
`paper.tex` and `[project] main`, replace the sections, and set
`before_refs` to the call's number. `paperkit init --profile usenix` writes
a configuration like this one into an existing project.
