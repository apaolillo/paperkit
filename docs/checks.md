# Checks reference

`paperkit build` runs the checks after a successful build, and `paperkit
check` runs them again on existing output without rebuilding. Both run in the
Docker image by default, where every tool is installed; `--no-docker` uses the
host's tools instead.

Each check reports one of four states:

| State | Meaning | Effect on the verdict |
|---|---|---|
| clean | Nothing found | none |
| warning | Something to look at | "Build OK with warnings" |
| error | Something that will cost you | "Build has errors" |
| skipped | The tool or the input was missing | counted as a warning, so it never passes silently |

A check that cannot run is deliberately not reported as clean. The one
exception is a check the configuration switches off, or one with nothing to
do, such as the bibliography checks in a project with no `bib` set: those are
clean and say why.

The page-limit check is advisory: it prints in red when you are over, but it
does not turn the verdict into "Build has errors", because being over the
limit is a fact about the paper rather than a defect in the build.

## Exit status

`paperkit build` and `paperkit check` exit with the verdict they printed:

| Situation | Exit status |
|---|---|
| Everything clean | 0 |
| Warnings or skipped checks | 0 |
| Any error, or a target that produced no PDF | 1 |
| Over a page limit | 0, since the page check is advisory |
| Any of the above, with `--strict` | 1 unless everything is clean |

The default is deliberately forgiving: a paper with three overfull boxes is
still a paper you can submit, and failing on that trains people to ignore the
exit status. `--strict` is for a paper repository's own CI, where a new
warning, a check that could not run, or going over the limit should all stop
the pipeline.

The status travels out of the container, so `paperkit check` in Docker
reports what the inner run found.

## The checks

| Check | Catches | Needs | Switch |
|---|---|---|---|
| LaTeX | Errors and warnings in `<main>.log` | - | always on |
| BibTeX or Biber | Errors and warnings in `<main>.blg` | - | runs when the build wrote a `.blg` |
| Toolchain | A PDF built by a different TeX Live than the configured one | - | `[texlive] source = "upstream"` |
| Boxes | Overfull and underfull boxes | - | `[checks] overfull_boxes` |
| Fonts | Unembedded fonts, and Type 3 bitmap fonts | `pdffonts` | `[checks] font_embedding`, `no_type3` |
| Non-ASCII | Non-ASCII bytes in the sources | - | `[checks] non_ascii` |
| Trailing whitespace | Lines ending in spaces | - | `[checks] trailing_whitespace` |
| Final newline | Files not ending in exactly one newline | - | `[checks] final_newline` |
| Unused bib entries | Entries no target cites | - | `[checks] unused_bib` |
| Floats | Figures, tables, listings and algorithms the text never refers to, or that have no label | - | `[checks] unreferenced_floats` |
| BibTeX tidy | A bibliography bibtex-tidy would reformat, and duplicate entries | `bibtex-tidy` | `[checks] bibtex_tidy` |
| Pages/Limit | A paper over its page budget | `pdfinfo`, `pdftotext` | `[page_limits]` |
| Typst | Errors and warnings typst printed, font substitutions included | - | Typst projects, always on |
| Source date | A build with no timestamp to pin itself to: `source_date_epoch = "git"`, no repository and no `SOURCE_DATE_EPOCH`, so the PDF is dated now and not reproducible | - | shown only when it happens |
| Plots | Committed figures that differ from what the `[plots]` scripts generate, a script that fails, leftover figures | the plot environment | `[checks] plots`, off by default |
| Typst packages | Universe packages the build downloaded that `[typst] packages` does not declare | - | Typst projects, always on |

### LaTeX, BibTeX and Biber logs

Reads the log the build wrote and reports its errors and warnings. The label
says Biber or BibTeX depending on the backend, so the report names the tool
that actually ran. A log that does not exist, because that stage never ran,
contributes nothing rather than an error.

### Typst, Typst packages

For a Typst project the log is what `typst compile` printed, kept in
`<main>.log` behind a `typst <version>` line. Errors and warnings are
counted and listed with their file and line; a font family the build could
not find is a warning here, which is the point of keeping system fonts out of
a build. Boxes, BibTeX logs and the `.bbl` do not exist for Typst and stay
out of the report.

The packages check reads the compilation's dependency list and names every
Universe package it used that `[typst] packages` does not declare: those were
downloaded during the build, which is the network dependency declaring them
removes. Packages from a local namespace are never reported.

### Toolchain

For a Typst project, the banner is compared with the pinned `[typst] version`
and a build with another typst, usually a `--no-docker` build on the host,
is a warning. For LaTeX, only with `[texlive] source = "upstream"`. The report's TeX Live line comes
from the first line of the build log, not from asking the local binary, so it
describes the engine that made the PDF. This check compares that banner with
the configured TeX Live and warns when they cannot be the same: a
distribution-patched banner such as `TeX Live 2022/dev/Debian` means the PDF
came from the host, usually from a `--no-docker` build, not from the pinned
image. A snapshot accepts its own year or the one before, since a snapshot
taken in January still carries the previous release.

### Fonts

Lists the PDF's fonts with `pdffonts`. An unembedded font is an error:
publishers reject such a PDF, and it renders with substituted glyphs on a
machine that lacks the font. A Type 3 font is a warning: it is embedded, so
the PDF is valid, but Type 3 fonts are bitmaps that print poorly and search
badly.

Type 3 fonts usually come from one of two places. matplotlib emits them by
default, which `matplotlib.rcParams["pdf.fonttype"] = 42` fixes by switching
to TrueType. METAFONT bitmap fonts appear when a Computer Modern variant is
not available as Type 1, which installing `cm-super` fixes; the paperkit
image has it, with either TeX Live source.

Every run writes the full listing to `<output_dir>/<main>/fonts.txt`. When
Type 3 fonts are found, the check also reports which pages they are on, so
you can find the offending figure with
`pdffonts -f <page> -l <page> <main>.pdf`.

Set `no_type3 = false` to keep the embedding check and drop the Type 3
warning.

### Non-ASCII, trailing whitespace, final newline

Source hygiene across the main files and `content_dirs`. Non-ASCII characters
are worth avoiding in LaTeX sources because a stray typographic quote or
en dash behaves differently across engines and encodings; the check prints the
file, the line number and the line, so the fix is mechanical. Use the LaTeX
spellings instead: `--`, `---`, `\'{e}`.

### Floats

A figure, table, listing or algorithm that no sentence points at is usually
a leftover from an earlier draft, and venues ask that every float be
referenced. The check reports, per target:

- a float whose label is never used: `Figure 4 (page 6) is never referenced:
  fig:setup`;
- a captioned float with no label, which nothing can refer to.

The floats come from the build, not from the sources: every `\caption`
writes an entry for the list of figures (or tables, listings, algorithms) to
the `.aux`, whether or not the list is printed, and the labels are there
with the number they resolved to. So a float in a file that is no longer
input does not exist for the check, and any float environment a class or
package defines is covered. A `\label` placed before its `\caption` takes
the number of the section instead, and the float is then reported as having
no label, which is the bug.

References leave no trace in the `.aux`, so that half is read from the
sources: the main file with everything it inputs, comments removed. A label
is used when its key appears as an argument of any command other than its
own `\label`, so `\ref`, `\cref{a,b}`, `\autoref`, `\hyperref[key]` and a
project's own `\figref` all count, with nothing to configure. Two more
rules keep the result honest:

- A range covers what lies inside it: after `Figures~\ref{fig:a}
  to~\ref{fig:d}`, `\ref{fig:a}--\ref{fig:d}` or `\crefrange{fig:a}{fig:d}`,
  the figures between the two are referenced.
- A float with sub-floats is referenced when one of its parts is, and the
  parts are not reported on their own.

A label whose key is assembled by a macro (`\label{fig:#1}`) appears nowhere
in the sources as a whole, so the check cannot search for it: such a float
is listed as "not checked" and never as unreferenced.

For Typst both halves come from `typst query`, recorded at build time: the
figures with a caption and a number, and the references. A figure without a
caption is Typst's way of placing an image and is left alone.

The check is per target: a figure of the paper that only the supplementary
material refers to is unreferenced in the paper. Slides are where it does
not fit, a captioned figure on a slide is rarely referred to; switch it off
for such a project, or name the exceptions:

```toml
[checks.unreferenced_floats]   # or simply: unreferenced_floats = true | false
ignore = ["fig:teaser"]        # labels never reported
unlabelled = false             # do not report floats without a label
```

### Unused bib entries

An entry is unused when no target that uses its bib file cites it. paperkit
takes the truth from the build, not from a regex over the sources: for each
target it reads `\bibdata` and `\citation` from the `.aux` (following
`\@input`, and treating `\nocite{*}` as using everything), or the `.bcf` when
biber is configured. Entries listed in `ignore` are never reported, and
`@string`, `@preamble` and `@comment` blocks are not entries.

With several mains sharing one bib file the result is reported once per bib
file, not once per target, so an entry cited only by the extended version is
not reported as unused when you check the short one.

When only some targets are built or checked, the others still have to be
accounted for. paperkit uses their existing `.aux` if it is newer than every
source that could change it; failing that, and with `draft_pass = true`, it
runs one draft pass (no PDF) into a temporary directory to learn their
citations. If that is off, fails, or no engine is installed, those entries are
reported as "other targets not checked" rather than as unused. The check never
claims an entry is unused on incomplete information.

### BibTeX tidy

Runs bibtex-tidy on a copy of the bibliography with the profile's arguments
and reports whether the file is already tidy, plus any duplicate entries it
finds. Nothing is modified: `paperkit bibtidy` is the command that rewrites
the file, and it uses the same arguments, so a tidy run always satisfies the
check.

bibtex-tidy needs a terminal to produce output; paperkit allocates one in the
container, which is why the check is reliable there and can be skipped on a
host without the tool.

### Pages and limits

Counts the pages of the PDF and the pages of content before the references and
the acknowledgments, and compares them with `[page_limits]`. The sections are
found by their headings, first in the `.aux` table of contents and then by
scanning the text with `pdftotext`, so a starred `\section*{Acknowledgment}`
that writes no TOC entry is still found, as are small-caps headings that
extract as `R EFERENCES`. Reading order comes from `pdftotext`, so one-column
and two-column layouts both work.

A section that begins mid-page counts that page against the budget. By
default the references and the acknowledgments are both exempt and the budget
ends at whichever comes first; `ack_counts_as_content = true` makes the
references the only exempt tail, and the report then says "acks counted".

In a project with several targets the limits of `[page_limits]` are those of
the first one. Another target is held to a limit only when it has a table of
its own, `[page_limits.targets.NAME]`; without one its row shows the counts
and `no limit`, and is never flagged.

`[project] stage`, or `--stage NAME` for one run, applies the limits of a
`[page_limits.stages.NAME]` table, for a venue whose camera-ready limit
differs from the submission's. The row then starts with the stage's name.

## Turning a check off

Every check is a key in `[checks]` (see
[configuration.md](configuration.md)), so switching one off is one line:

```toml
[checks]
non_ascii = false          # a paper with names that need accents in the source
no_type3 = false           # keep the embedding check, accept bitmap fonts
unused_bib = false         # or: [checks.unused_bib] ignore = ["key"]
unreferenced_floats = false  # or: [checks.unreferenced_floats] ignore = ["fig:x"]
```

Prefer narrowing a check to switching it off: `ignore` for a single bib entry
that is staged for a later version, `no_type3 = false` rather than
`font_embedding = false` when a figure's bitmap fonts are acceptable.
