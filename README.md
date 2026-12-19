# paperkit

[![checks](https://github.com/apaolillo/paperkit/actions/workflows/checks.yml/badge.svg)](https://github.com/apaolillo/paperkit/actions/workflows/checks.yml)
[![PyPI](https://img.shields.io/pypi/v/paperkit)](https://pypi.org/project/paperkit/)

Reproducible builds and pre-submission checks for research papers. paperkit
builds your paper in a container composed from a config file, then checks it
for the problems that get submissions desk-rejected or camera-ready PDFs
bounced: page limits, Type 3 or unembedded fonts, LaTeX errors, overfull
boxes, unused bibliography entries. It builds LaTeX and Typst papers.

## Features

- **Container builds**: reproducible builds in Docker via
  [pythainer](https://github.com/apaolillo/pythainer), with every engine
  (pdflatex, lualatex, xelatex) and bibliography tool (bibtex, biber)
  installed, or builds on the host.
- **Pinned TeX Live**: optionally install TeX Live from a dated snapshot, so
  every image rebuild gets the same package set.
- **Page limits**: report total pages and pages before references and
  acknowledgments, and flag a paper over its configured limits. With several
  targets the limit is the paper's, not its supplementary material's, and a
  camera-ready limit can sit next to the submission's.
- **Pre-submission checks**: LaTeX and bibliography log errors, overfull
  boxes, font embedding and Type 3 fonts, non-ASCII characters, trailing
  whitespace, final newlines, unused bibliography entries, bibtex-tidy.
  The bibliography is only reformatted after BibTeX has read it without a
  syntax error, and is restored if an entry would be lost.
- **Several targets per project**: build a paper and its companion documents
  in parallel, or just one of them; bibliography checks look at every target
  sharing a bib file.
- **Submission plumbing**: a source archive with configurable include and
  exclude patterns, and the title and abstract exported as plain text for
  pasting into submission forms.
- **Reproducible figures**: declare the interpreter, the pinned packages and
  the plot scripts, and `paperkit plot` regenerates every figure to the same
  bytes on every machine; `--check` compares with the committed ones.
- **Made for CI**: `--strict` turns every warning into a failing exit
  status, `paperkit image` builds the image in one job for the next job to
  run in, and `-v` prints every command as a line you can paste.
- **Profiles**: a venue's rules as defaults, for ACM, IEEE, LNCS and USENIX
  papers and their Typst siblings.

## Typst

Set `engine = "typst"` and the main file is `<main>.typ`; everything else in
the config means the same. A Typst project builds in an image without TeX
Live, a fraction of the size, around a pinned Typst release verified by its
checksum, and the checks that read the PDF (fonts, page limits) or the sources
(non-ASCII, whitespace) work unchanged. Citations come from `typst query`, the
build-derived truth the `.aux` is for LaTeX; Typst's own diagnostics are the
log; the archive is exactly the files the compilation read, from
`typst compile --deps`.

Two things make a Typst build depend on the machine unless the project says
otherwise, and `[typst]` closes both: fonts, which Typst takes from the system
by default and substitutes silently when a family is missing, so system fonts
are off and the project lists its own `fonts` directories (fonts installed in
the image are visible); and Universe packages, fetched over the network on
first import, so the project declares them and the image build fetches them
once. An import nobody declared still builds, and the report says so.

```toml
[build]
engine = "typst"

[typst]
version = "0.15.1"
packages = ["@preview/charged-ieee:0.1.4"]
fonts = ["fonts"]

[profile]
name = "typst-ieee"      # typst | typst-acm | typst-ieee
```

`paperkit init --typst` writes that template. The `typst-acm` and `typst-ieee`
profiles mirror their LaTeX siblings for Typst Universe's templates
(`faithful-acmart`, `charged-ieee`): the same page rule, Typst sources in the
archive, no `.bbl`. Building Typst from source instead of the release binary,
PDF/A, Hayagriva bibliographies and local package namespaces are covered in the
[configuration reference](https://github.com/apaolillo/paperkit/blob/main/docs/configuration.md).

## Why paperkit

Plenty of tools build LaTeX. paperkit sits one level up from them, and most
projects will use it next to one of these rather than instead of it.

| Tool | What it is | Where paperkit differs |
|---|---|---|
| **latexmk**, **arara** | Build automation: run the engine and BibTeX until the document is stable, driven by flags or by directives in the source | paperkit runs that loop too, but inside a container with a pinned TeX Live, and goes on to check the result and package the submission. It is not a build *rule* system; a project that needs one can still call `latexmk` on the host. |
| **Tectonic** | A self-contained XeTeX engine that fetches packages on demand from a pinned bundle, reproducible by design | The same goal for the engine, reached differently: Tectonic replaces TeX Live with its own bundle and offers XeTeX only; paperkit keeps the stock engines, pdflatex included, which most venue classes assume, and pins a dated TeX Live snapshot instead. Nothing in Tectonic covers the checks or the archive. |
| **Island of TeX** and other **TeX Live images** | Ready-made Docker images, one per TeX Live release | The closest thing to paperkit's image layer, and a fine way to get a pinned TeX Live. paperkit composes its image from the project's config instead, adds the check tools (poppler, bibtex-tidy, pandoc), pins by date rather than by yearly release, and then does something with the image: builds, checks, exits with a verdict. |
| **Overleaf** | The editor, the collaboration, and a compile button | Not a competitor: paperkit works on the git clone of an Overleaf project, as a local build that is byte-reproducible and a pre-submission check Overleaf does not run. The config file lives in the project, so every co-author gets the same build. |

What none of the above do, and paperkit does: tell you *before* submission
that a figure carries a Type 3 font, that you are one page over once the
acknowledgments are counted the way the venue counts them, that three
bibliography entries are never cited, and that the archive you are about to
upload would compile without BibTeX. Those are the things that come back
from a publisher as a rejected camera-ready, and each is cheap to check once
a build is reproducible.

## Installation

Requires Python 3.12+ and, for container builds, Docker.

```bash
pip install paperkit
# or, as an isolated command-line tool:
uv tool install paperkit
```

## Quick start

```bash
# Generate a config file
paperkit init

# Build the paper (in Docker by default)
paperkit build

# Build on host (no Docker)
paperkit build --no-docker

# Run checks only (on existing build output, in Docker by default)
paperkit check

# Tidy the bibliography (add --no-sort to keep the entry order)
paperkit bibtidy

# Regenerate the figures declared under [plots]
paperkit plot

# Open a shell in the container, to try something by hand
paperkit shell

# Create submission archive
paperkit zip
```

## Examples

[examples/](examples/) holds a complete project per profile, LaTeX and
Typst, each with a commented `.paperkit.toml` and a README saying what it
shows: the smallest project, an ACM paper with its supplementary material
and a pinned TeX Live, IEEE, LNCS and USENIX papers with their venue's page
rule, and Typst papers in Universe's IEEE and ACM templates. Clone, enter one
and run `paperkit build`; copy it to start your own.

## Configuration

paperkit looks for `.paperkit.toml` in the current directory or any parent.
Every key is optional; the example below shows the common ones, and the
[configuration reference](https://github.com/apaolillo/paperkit/blob/main/docs/configuration.md)
documents every section and key with its default.

```toml
[project]
main = "paper"
content_dirs = ["content"]
bib = "references.bib"

[build]
engine = "pdflatex"         # pdflatex | lualatex | xelatex
passes = 3                  # 4th pass enables pbalance
shell_escape = true
bibtex = true               # use bibtex after pass 1
biber = false               # use biber instead of bibtex
output_dir = "out"
source_date_epoch = "git"   # timestamp builds are pinned to; see below

[docker]
base_image = "ubuntu:26.04"
image_name = "paper-builder"
extra_packages = []         # additional APT packages

[checks]
non_ascii = true
trailing_whitespace = true
final_newline = true
unused_bib = true
unreferenced_floats = true  # floats the text never refers to
font_embedding = true       # requires poppler-utils
no_type3 = true             # warn on Type 3 (bitmap) fonts (part of font_embedding)
                            # full listing + Type 3 pages: out/<main>/fonts.txt
overfull_boxes = true
bibtex_tidy = { enabled = true, version = "1.16.1", sort = true }

[page_limits]                    # optional; without it the pages are only reported
total = 14                       # max pages, references included
before_refs = 14                 # max pages of content before the references
before_ack = 13                  # max pages of content before the acknowledgments
ack_counts_as_content = false    # see below

[zip]
name = "paper"
include = [
    "{main}.tex",
    "content/*.tex",
    "content/references.bib",
]
exclude = ["*.aux", "*.log", "*.out", "*.blg", "*.bbl"]
include_bbl = false         # also ship each main's compiled bibliography

[profile]
name = "base"               # base | acm | ieee | lncs | usenix | typst | typst-acm | typst-ieee
```

## Commands

| Command | Description |
|---|---|
| `paperkit build [NAMES]` | Build the paper PDFs (Docker by default) |
| `paperkit build --no-docker` | Build directly on the host |
| `paperkit shell` | Open an interactive shell in the Docker container |
| `paperkit image` | Build the project's Docker image and stop there; `-q` prints only its tag, `--dockerfile` prints the Dockerfile without building |
| `paperkit check [NAMES]` | Run checks on existing build output (Docker by default) |
| `paperkit check --no-docker` | Run checks with the host's tools |
| `paperkit bibtidy` | Run bibtex-tidy on the bib file (in-place), after BibTeX has checked its syntax; `--no-sort` keeps the entry and field order, `--force` tidies despite a syntax error |
| `paperkit plot [NAMES]` | Regenerate the figures declared under `[plots]`; figures whose bytes changed are copied back |
| `paperkit plot --check` | Regenerate aside and compare with the committed figures; exit 1 on a difference, change nothing |
| `paperkit zip` | Create submission archive; `--bbl` adds the compiled bibliographies |
| `paperkit init` | Generate a `.paperkit.toml` template (`--texlive distro` for the base image's packages, `--typst` for a Typst project) |
| `paperkit texlive-update` | Move `[texlive]` to the newest dated snapshot (`--check` to only report) |

Global options: `--config PATH` (config file), `-v/--verbose`, `-V/--version`.

`-v` goes before the command (`paperkit -v build`) and shows what paperkit
runs: the Docker build and run commands, and then each tool inside, as a
line that can be pasted into `paperkit shell`, with the variables paperkit
adds: the engine passes, bibtex or biber, `typst compile`, the plot scripts
with their arguments and their output, bibtex-tidy, and the PDF tools the
checks use. The full LaTeX log stays in `out/<main>/<main>.log`.

`build` and `check` exit 1 when the report says the build has errors, or when
a target produced no PDF, and 0 on warnings. `--strict` also fails on
warnings, skipped checks and page-limit overruns, which is what a paper
repository's own CI usually wants. `--stage NAME` applies the page limits of
a `[page_limits.stages.NAME]` table for that run;
[docs/ci.md](https://github.com/apaolillo/paperkit/blob/main/docs/ci.md)
shows a pipeline in one job and one in two stages, the image built by
`paperkit image` and the paper built inside it.

## Checks

What each check catches, when it is skipped rather than run, and how to
narrow one instead of switching it off: the
[checks reference](https://github.com/apaolillo/paperkit/blob/main/docs/checks.md).

| Check | What it does |
|---|---|
| LaTeX log | Parse `.log` for errors and warnings |
| BibTeX/Biber log | Parse `.blg` for errors and warnings |
| Boxes | Count overfull and underfull boxes |
| Toolchain | With `[texlive] source = "upstream"`: warn if the log shows the PDF was built with another TeX Live (e.g. the host's, via `--no-docker`) |
| Fonts | Verify all fonts are embedded (`pdffonts`) |
| Non-ASCII | Flag non-ASCII characters in `.tex` source |
| Trailing whitespace | Detect lines with trailing spaces |
| Final newline | Ensure each file ends with exactly one `\n` |
| Unused bib entries | Find bib entries no target cites, once per bib file (see below) |
| Floats | Find figures, tables, listings and algorithms the text never refers to, or that have no label ([how](docs/checks.md#floats)) |
| BibTeX tidy | Check bibliography formatting with bibtex-tidy (the same arguments `paperkit bibtidy` would apply), report duplicates and a file BibTeX cannot parse |
| Pages/Limit | Count the pages, and compare them with `[page_limits]` (see below) |
| Plots | With `[checks] plots = true`: regenerate the `[plots]` figures and compare them with the committed ones |
| Source date | Shown only when a build has no timestamp to pin itself to, so its PDF is not reproducible |
| Typst, Typst packages | For Typst projects: the compiler's diagnostics, and Universe packages the build fetched that `[typst] packages` does not declare |

**Unused bib entries across targets.** With several mains sharing a bib file,
an entry is unused only if no target using that file cites it. paperkit reads
which bib files each target uses and what it cites from the target's `.aux`
(`\bibdata`, `\citation`, including `\@input` files and `\nocite{*}`) or, with
biber, its `.bcf`; no configuration is needed. With several targets, the
result is printed once per bib file in a "Bibliography" block.

When only some targets are built or checked (`paperkit build paper`), the
others are taken from their existing `.aux` if it is newer than their sources,
else from one draft LaTeX pass into a scratch directory (no PDF; the real
output is untouched). If that is disabled or fails, entries not cited by the
checked targets are listed as "other targets not checked", never as unused.

```toml
[checks.unused_bib]      # or simply: unused_bib = true | false
ignore = ["some_key"]    # never reported as unused (e.g. staged for later)
draft_pass = true        # resolve other targets with a draft pass when needed
```

**Page limits.** `[page_limits]` reports the total pages and the pages of
content before the references and the acknowledgments, and flags a paper over
its limits. A section starting mid-page counts that page. The sections are
found by their headings, so nothing has to be marked up in the source.

By default the acknowledgments and the references are both exempt: the
counted content ends at whichever comes first. Many venues (most ACM and
USENIX calls, for instance) exempt only the references and count
acknowledgments as text. Set `ack_counts_as_content = true` for those, and the
budget ends at the references heading instead:

```toml
[page_limits]
before_refs = 14
ack_counts_as_content = true   # acks sit inside the 14 pages
```

With several targets, these are the limits of the first one. A supplementary
file or a preprint has none unless it gets its own table,
`[page_limits.targets.NAME]`, and its pages are still reported.
A venue that allows more pages after acceptance is a stage:
`[page_limits.stages.NAME]` holds its limits, selected by `[project] stage`
or `--stage NAME`.

A check whose tool is missing (e.g. `pdffonts`, `bibtex-tidy`) is reported as
**skipped** (yellow) and makes the verdict "OK with warnings", so it never
passes silently. `paperkit check` runs in the Docker image by default, where
all tools are installed; `--no-docker` uses the host's. The TeX Live line of
the report comes from the build log, i.e. it names the engine that produced
the PDF, wherever the report is generated.

**Shipping the compiled bibliography.** Publishers often compile a submission
without running BibTeX, and ask for the `.bbl` alongside the sources (Springer's
LNCS checklist, for instance). `include_bbl = true`, or `paperkit zip --bbl`,
copies each included main's `<main>.bbl` out of the build directory and stores
it next to its `.tex` in the archive, which is where a publisher looks for it.
Build first: if a `.bbl` is missing the command stops and says so rather than
shipping an archive that cannot be compiled, and if a `.bbl` is older than its
`.tex` or the bib file, it warns that the archive may not match the sources.

## Figures

Figures generated by scripts are byte-reproducible only with the same
interpreter and the same package versions; otherwise two authors regenerate
the same plot into different bytes, and git reports a binary conflict. A
`[plots]` section pins all of it and lists the script runs:

```toml
[plots]
python = "3.14.4"                                  # exact; uv installs it, the machine's own is never used
requirements = "figures/scripts/requirements.txt"  # exact pins, name==version

[[plots.entry]]
name = "overhead"
script = "figures/scripts/plot_overhead.py"
args = ["figures/data/overhead.csv", "figures/generated/overhead.pdf"]
outputs = ["figures/generated/overhead.pdf"]
```

`paperkit plot` runs the entries in an environment baked into the project's
image, in a shadow of the project, and copies back only the figures whose
bytes changed. `paperkit plot --check` changes nothing and says, per figure,
whether a regeneration is identical to the committed file. With `[checks]
plots = true`, every build runs that check. Scripts get `SOURCE_DATE_EPOCH`
from `[build] source_date_epoch`. The
[configuration reference](https://github.com/apaolillo/paperkit/blob/main/docs/configuration.md)
has the details, and [examples/usenix](examples/usenix/) a working project.

## Profiles

A profile carries what a venue's document class implies, as defaults under
your `.paperkit.toml`: anything the file sets wins.

- **`base`**: ships the main files, `content/`, every `.bib` and `*.sty` in
  the archive; bibtex-tidy with `--curly --blank-lines --sort=key --duplicates=key,doi,citation --no-escape --sort-fields --trailing-commas --remove-empty-fields --enclosing-braces=title --align=13`
  (`sort = false` drops the two reordering arguments).
- **`acm`** (the default): also ships `acmart.cls`, `ACM-Reference-Format.bst`
  and the compiled `.bbl`, as TAPS compiles without BibTeX; builds with four
  passes so `pbalance` can balance the last page; counts the acknowledgments
  as content, as ACM calls do.
- **`ieee`**: also ships `IEEEtran.cls`, `IEEEtran.bst` and the `.bbl`, as PDF
  eXpress compiles without BibTeX.
- **`lncs`**: also ships `llncs.cls`, `splncs04.bst` and the `.bbl`, which
  Springer's camera-ready checklist asks for.
- **`usenix`**: counts the acknowledgments as content, as USENIX calls state
  their limits ("N pages, not including references"); submission is a PDF, so
  nothing to add to the archive.
- **`typst`**, **`typst-acm`**, **`typst-ieee`**: for Typst papers; the venue
  rules of their siblings, Typst sources and bibliographies in the archive, no
  `.bbl`. `typst-ieee` also installs TeX Gyre in the image, which Universe's
  `charged-ieee` sets.

`paperkit init --profile ieee` writes the profile's values into the generated
file, so nothing is hidden behind the name. The exact defaults are listed in
the [configuration reference](https://github.com/apaolillo/paperkit/blob/main/docs/configuration.md).

## Docker

The Docker image includes all engines and tools regardless of the current config, so switching between pdflatex/lualatex or bibtex/biber requires no rebuild.

Pre-installed: TeX Live (all major collections + luatex + xetex), biber, pygments, poppler-utils, pandoc, npm, bibtex-tidy.
A Typst project gets a much smaller image, without TeX Live, around the
pinned Typst release. A project with `[plots]` gets one more layer: uv, the
declared CPython and the pinned packages.

The paperkit inside the image is the one installed on the host: the same
release from PyPI, or a copy of the installed code when it comes from a git
URL or a checkout. `[docker] platform` builds and runs the image for another
architecture (`linux/amd64`, `linux/arm64`). `paperkit image --dockerfile`
prints what the image is made of.

### Reproducible builds

Two builds of the same sources differ in three places, all written by the PDF
writer: the creation and modification dates, the random tags of subsetted
fonts (`VHDZTM+Calibri` one run, `EJHWCU+Calibri` the next), and the trailer
`/ID`. paperkit pins all three, so rebuilding gives byte-identical output.

Every engine, bibtex and biber run gets `SOURCE_DATE_EPOCH` and
`FORCE_SOURCE_DATE`, on the host and inside the container alike. The
timestamp comes from `[build] source_date_epoch`:

| Value | Meaning |
|---|---|
| `"git"` (default) | the committer date of HEAD |
| an integer | that epoch |
| an ISO date or date-time | that moment (dates are UTC midnight) |

A `SOURCE_DATE_EPOCH` already set in your environment wins over the config.
Outside a git repository, or before the first commit, paperkit warns that the
build is not reproducible and uses the current time. The report prints the
timestamp it used, so you can tell what a given PDF was built with:

```
Source date  1789898400 (2026-09-20 10:00:00 UTC, from git)
```

The archive is pinned the same way: `paperkit zip` stores the build
timestamp on every entry rather than the files' own modification times, which
git does not restore, and keeps only the executable bit of each mode. The same
sources therefore archive to the same bytes from a fresh clone, on another
machine.

The trailer `/ID` needs help on older toolchains: from TeX Live 2024 on,
xdvipdfmx derives it from the epoch, but earlier versions do not, so paperkit
pins it from the epoch and the main's name (each main of a project gets its
own). Your sources are untouched: the definition is passed on the engine's
command line.

### TeX Live from a dated snapshot

`paperkit init` writes a `[texlive]` section pinned to a dated snapshot that
this release was tested against, so a new project gets a reproducible TeX
Live and a working `minted` without any network lookup at init time. Use
`paperkit init --texlive distro` for the base image's `texlive-*` packages
instead, which is whatever the distribution ships and changes (or disappears)
as it moves on.

With `source = "upstream"` paperkit runs the official `install-tl` against a
tlnet repository, and a dated snapshot gives the same package set on every
image rebuild:

```toml
[texlive]
source = "upstream"            # "distro" (default) | "upstream"
snapshot = "2026-09-18"        # dated snapshot from texlive.info
tlpdb_sha512 = "bcd7c792..."   # optional: pin the snapshot's package database
scheme = "small"               # install-tl scheme (without "scheme-")
collections = [                # added on top of the scheme (without "collection-")
    "latexextra", "fontsrecommended", "fontsextra", "publishers",
    "mathscience", "pictures", "bibtexextra",
]
packages = []                  # extra individual packages (installed with tlmgr)
docs = false                   # install documentation files
sources = false                # install source files
```

Repository selection, highest precedence first:

| Key | Repository |
|---|---|
| `repository = "https://..."` | Any tlnet URL, e.g. a private mirror |
| `snapshot = "YYYY-MM-DD"` | `https://www.texlive.info/tlnet-archive/YYYY/MM/DD/tlnet` |
| `year = 2025` | Frozen final repository of a closed release, from the TUG historic archive |
| none | Live CTAN mirror: current packages, **not reproducible** (paperkit warns) |

`snapshot` and `year` are mutually exclusive. Collection names are TeX Live's,
not Debian's: Debian's `texlive-science` is `mathscience`, and
`texlive-latex-extra` is `latexextra`.

TeX Live is installed under `/opt/texlive` (added to `PATH`), `tlmgr` is left
pointing at the same repository so later `tlmgr install` calls cannot pull
newer packages, and no distro `texlive-*` packages are installed. The TeX Live
layer comes before paperkit's tools, so it only rebuilds when `[texlive]` or
the base image changes. `minted` works out of the box: TeX Live ships
`latexminted` with its Python dependencies, and only a system `python3` is
needed. This is the recommended setup on `ubuntu:26.04`, whose distro
`minted` and `latexminted` versions do not work together.

**What is pinned.** The snapshot fixes the TeX Live package set: install-tl
checks every downloaded package against the snapshot's package database
(`tlpkg/texlive.tlpdb`), and `tlpdb_sha512` fixes that database itself. The
image build fails before downloading anything if the snapshot's database
changed. To get the value:

```bash
curl -fsSL https://www.texlive.info/tlnet-archive/YYYY/MM/DD/tlnet/tlpkg/texlive.tlpdb.sha512
```

The base image is not pinned by the snapshot. It hardly matters once TeX comes
from the snapshot (it only provides perl, python3 and paperkit's tools), but it
can be pinned by digest:

```toml
[docker]
base_image = "ubuntu:26.04@sha256:<digest>"
```

(`docker pull ubuntu:26.04 && docker image inspect --format '{{index .RepoDigests 0}}' ubuntu:26.04`
prints it.)

**Availability.** texlive.info is a single volunteer-run host. If it becomes
unavailable, use `year = ...` for a closed release (the TUG historic archive is
mirrored), or keep a copy of the snapshot on your own server and set
`repository`.

**Bumping.** `paperkit texlive-update` looks up the newest published snapshot,
rewrites `snapshot` and `tlpdb_sha512` in `.paperkit.toml` and leaves the rest
of the file alone; `--check` reports the move without editing. It is the only
command that goes online: builds never do. Rebuild afterwards and diff the
output PDF against the previous build. To move by hand, change `snapshot` and
update `tlpdb_sha512` with the command above.

## Development

Development uses [uv](https://docs.astral.sh/uv/); `uv.lock` pins the
development tools, so everyone formats and lints with the same versions.

```bash
uv sync                      # create .venv with paperkit and the dev tools
./scripts/all_checks.sh      # headers, format, lint, types, tests (all below)

uv run ruff check src tests  # linting (--fix applies the safe fixes)
uv run ruff format src tests # formatting
uv run mypy src              # type checking
uv run pytest                # tests

./scripts/build_fixtures.sh --docker   # real builds of tests/papers and examples/, through the images
./scripts/qualify.sh --docker          # the external tools, against what paperkit assumes of them
```

The unit suite needs no TeX and runs in a second. The fixture papers and the
examples are the only thing that exercises a real build; CI runs them weekly
and when the build-related code changes, since they install a TeX Live.

Documentation lives in [docs/](docs/): the configuration reference, the
checks reference and the continuous integration guide.

Patches are welcome: [CONTRIBUTING.md](CONTRIBUTING.md) covers the checks a
pull request is expected to pass and the sign-off it carries. Releases follow
[RELEASING.md](RELEASING.md); changes are listed in
[CHANGELOG.md](CHANGELOG.md).
