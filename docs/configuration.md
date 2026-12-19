# Configuration reference

paperkit reads `.paperkit.toml` from the current directory or the nearest
parent that has one; `paperkit --config PATH` overrides the search. That
file's directory is the project root, and every path in it is relative to
that root.

Every key is optional. The defaults below are what paperkit uses when the key
is absent, so the shortest useful config is an empty file: one target called
`main`, built with pdflatex in Docker.

`paperkit init` writes a starting point with the common keys filled in.

## [project]

| Key | Type | Default | Meaning |
|---|---|---|---|
| `main` | string or list | `"main"` | Main `.tex` file(s), without the extension |
| `mains` | string or list | unset | Alias of `main`; both are merged if both appear |
| `content_dirs` | list | `["content"]` | Directories holding the other `.tex` sources |
| `bib` | string | `""` | The bibliography file; empty disables the bib checks |
| `stage` | string | unset | The stage whose page limits apply, see [Stages](#stages) |

A target name may be a glob, matched against `<root>/<pattern>.tex`:
`main = "paper*"` picks up every matching file, sorted, and a glob matching
nothing is an error rather than a silent empty build. Duplicates are dropped,
and the first name is the project's default target, used by `paperkit zip`
when `[zip] name` is unset.

`content_dirs` says where the source checks (non-ASCII, trailing whitespace,
final newline) look, and which files make an `.aux` stale for the unused-bib
check. The main files themselves are always included.

## [build]

| Key | Type | Default | Meaning |
|---|---|---|---|
| `engine` | string | `"pdflatex"` | `pdflatex`, `lualatex`, `xelatex`, or `typst` (see `[typst]`) |
| `passes` | integer | `3` | Engine passes per build |
| `shell_escape` | bool | `true` | Pass `-shell-escape`, which `minted` and `svg` need |
| `bibtex` | bool | `true` | Run bibtex after the first pass |
| `biber` | bool | `false` | Run biber instead of bibtex, for biblatex |
| `output_dir` | string | `"out"` | Build directory; each target writes `<output_dir>/<main>/` |
| `jobs` | integer | CPU count | Targets built in parallel |
| `source_date_epoch` | integer, string or `"git"` | `"git"` | Timestamp every tool builds with |

Three passes resolve references and citations for most papers. A fourth lets
acmart's `pbalance` balance the last page, at the cost of a slower build.

Set `jobs = 1` when one target includes another's PDF (`\includepdf`), so the
included one is finished before the including one starts.

`source_date_epoch` pins the PDF's dates, its font subset tags and its trailer
id, so the same sources produce byte-identical PDFs. It accepts a Unix epoch
(`1792877220`), an ISO date (`"2026-10-29"`), or `"git"`, which uses the
committer date of `HEAD`. An external `SOURCE_DATE_EPOCH` in the environment
wins over the config, so a release pipeline can impose its own. Outside a git
repository, `"git"` falls back to the current time and the build warns that it
will not be reproducible.

## [docker]

| Key | Type | Default | Meaning |
|---|---|---|---|
| `base_image` | string | `"ubuntu:26.04"` | Image the build image is layered on |
| `image_name` | string | `"paperkit-builder"`, `"paperkit-typst-builder"` for Typst | Tag of the built image |
| `extra_packages` | list | `[]` | Extra APT packages for this project |
| `debconf_selections` | list | `[]` | debconf answers pre-seeded before those packages install |
| `platform` | string | the machine's own | `"linux/amd64"` or `"linux/arm64"`: build and run the image for that platform |

Every engine, biber, and all the check tools are installed regardless of what
the config selects, so switching engine or bib backend never needs an image
rebuild.

Give `image_name` a project-specific value if you work on several papers: the
image is cached under that tag, and sharing one tag between projects with
different `extra_packages` means rebuilding it each time you switch.

`debconf_selections` answers the questions a package would otherwise ask, for
instance accepting a font licence:

```toml
[docker]
extra_packages = ["ttf-mscorefonts-installer"]
debconf_selections = ["ttf-mscorefonts-installer msttcorefonts/accepted-mscorefonts-eula select true"]
```

`platform` is for a project whose authors work on machines of different
architectures and need the same bytes from all of them, which matters for
generated figures (see `[plots]`). On a machine of another architecture the
image then runs under emulation: slower, TeX Live included, and identical.

## [texlive]

| Key | Type | Default | Meaning |
|---|---|---|---|
| `source` | string | `"distro"` | `"distro"` for the base image's packages, `"upstream"` for install-tl |
| `repository` | URL | unset | Explicit tlnet repository; highest precedence |
| `snapshot` | `"YYYY-MM-DD"` | unset | Dated texlive.info snapshot |
| `year` | integer | unset | Final repository of a closed TeX Live release |
| `tlpdb_sha512` | 128 hex chars | unset | Expected checksum of the repository's package database |
| `scheme` | string | `"small"` | install-tl scheme |
| `collections` | list | `[]` | Collections installed with tlmgr afterwards, without the `collection-` prefix |
| `packages` | list | `[]` | Individual packages installed with tlmgr |
| `docs` | bool | `false` | Install package documentation |
| `sources` | bool | `false` | Install package sources |

Unknown keys in this table are an error, not a typo that silently does
nothing, and so are `snapshot` and `year` together.

With `source = "distro"` the TeX Live version is whatever the base image
ships, and it changes when the image does. With `source = "upstream"`,
paperkit runs the official `install-tl` against a tlnet repository; a dated
`snapshot` then gives the same package set on every rebuild. `tlpdb_sha512` is
verified before anything is installed, so a repository that changed under you
fails the image build instead of producing a different TeX Live.

Resolution order is `repository` > `snapshot` > `year` > the live CTAN mirror,
and the last one warns, because a live mirror is not reproducible.

`scheme` is one of `basic`, `context`, `full`, `gust`, `infraonly`, `medium`,
`minimal`, `small`, `tetex`. Collections are named as TeX Live names them, so
`mathscience`, not Debian's `science`; paperkit rejects the Debian spelling
with the right one in the message. The scheme's own collections are always
kept, and the listed ones are added to them.

`paperkit init` pins a snapshot verified for the installed paperkit release,
and `paperkit texlive-update` moves `snapshot` and `tlpdb_sha512` to the
newest published one. It is the only command that uses the network.

## [typst]

Only read when `[build] engine = "typst"`. A Typst project builds in an image
without TeX Live: the pinned Typst binary, the check tools and paperkit.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `version` | `"X.Y.Z"` | the release verified for this paperkit | Typst release installed in the image |
| `sha256` | 64 hex chars | known for the default version | Checksum of the release tarball for this machine's architecture; required for any other version |
| `build_from_source` | bool | `false` | `cargo install --locked typst-cli` pinned to the version's tag, instead of the release binary |
| `fonts` | list | `[]` | Directories of fonts, relative to the root, searched recursively (`--font-path`) |
| `ignore_system_fonts` | bool | `true` | Do not search the machine's fonts; the embedded fonts, `fonts`, and fonts installed in the image are all a build sees |
| `packages` | list | `[]` | Universe packages as imported, `"@preview/charged-ieee:0.1.4"`, downloaded into the image when it is built |
| `packages_dir` | string | unset | A local packages tree on the host (namespaces as subdirectories), mounted read-only into the container |
| `pdf_standard` | string | unset | One of typst's `--pdf-standard` values, such as `a-2b`, for venues that require PDF/A |
| `extra_args` | list | `[]` | Further `typst compile` arguments, verbatim |

Unknown keys are an error, as for `[texlive]`.

Reproducibility works differently from LaTeX and needs less: Typst honors
`SOURCE_DATE_EPOCH` and nothing else varies between two compiles of the same
sources, with two exceptions that these keys close. Fonts: Typst searches the
machine's fonts by default and substitutes silently when a family is missing,
so the same sources render differently on another machine; with
`ignore_system_fonts = true` a build sees only the fonts Typst embeds
(Libertinus Serif, New Computer Modern, DejaVu Sans Mono), the project's own
`fonts` directories, and the fonts installed in the image by `[docker]
extra_packages` or a profile, which are part of the pinned environment; a
missing family is reported as a warning with the file and line that asked
for it. Packages:
an import from Typst Universe is fetched over the network the first time it
is used; listing it under `packages` fetches it when the image is built, so
builds themselves need no network. A package the sources import without
declaring it still works, downloaded at build time, and the report says so.

`build_from_source` exists for a version without a release binary. It
produces the same compiler but not the same bytes, needs a Rust toolchain in
the image, and takes minutes rather than seconds, so the release binary is the
default. `passes`, `bibtex`, `biber` and `[zip] include_bbl` mean nothing to a
Typst build (one pass, bibliography built in) and are ignored with a note.

## [plots]

Optional. A project that has it declares how its figures are generated, and
`paperkit plot` regenerates them the same way on every machine. A project
without it gets the image and the builds it had before.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `python` | `"X.Y.Z"` | required | Exact CPython the scripts run with, installed by uv |
| `requirements` | string | required | Requirements file of exact pins, relative to the root |
| `uv` | `"X.Y.Z"` | the release verified for this paperkit | uv release installed in the image |
| `uv_sha256` | 64 hex chars | known for the default version | Checksum of the uv tarball for the image's architecture; required for any other version |
| `ignore` | list | `[]` | Glob patterns for committed files next to the outputs that no entry is expected to produce |

Each run of a script is a `[[plots.entry]]` table, run in the order written:

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | string | required | What `paperkit plot NAME` selects; unique |
| `script` | string | required | The Python script, relative to the root |
| `args` | list | `[]` | Its arguments, verbatim; paths are relative to the root, where it runs |
| `outputs` | list | required | Every file the run must produce, relative to the root; no two entries share one |
| `env` | table | `{}` | Extra environment variables for this run |

```toml
[plots]
python = "3.14.4"
requirements = "figures/scripts/requirements.txt"
ignore = ["figures/generated/draft-*.pdf"]

[[plots.entry]]
name = "overhead"
script = "figures/scripts/plot_overhead.py"
args = ["figures/data/overhead.csv", "figures/generated/overhead.pdf", "--height", "2.7"]
outputs = ["figures/generated/overhead.pdf"]
```

Unknown keys are an error, in the table and in an entry.

**The environment.** Two machines with different versions of Python or
matplotlib produce the same figure and different bytes, and a binary
conflict in git each time someone regenerates. So nothing about the
environment is left to the machine. `python` is one exact version, never a
range, and uv installs that CPython itself: the one in the base image or on
the host is not used, so the version does not move when they do. Every line
of `requirements` must be an exact pin, `name==version`; a range, a URL, an
include or an editable install is refused. The packages are installed
without resolving dependencies and the result is then checked for
completeness, so a dependency the file does not pin is an error, not
something downloaded on the day. If every line also carries `--hash`
options, as `uv pip compile --generate-hashes` writes them, the install
requires them; hashes on some lines only are refused.

By default the environment is a layer of the project's image, built once and
rebuilt only when `python`, `requirements` (the file's content) or `uv`
change. It sits after TeX Live, so projects with and without plots still
share those layers. `paperkit plot --no-docker` uses a uv environment on the
host instead, under `~/.cache/paperkit/plots/`, keyed by the interpreter and
the requirements; it needs uv, and refuses to run without it rather than
fall back to another Python. Once an environment exists, nothing goes
online.

**The run.** Scripts run from the project root with `SOURCE_DATE_EPOCH` set
from `[build] source_date_epoch`, so a script can date its PDF from it
instead of repeating the date, and with `PYTHONHASHSEED=0`, `TZ=UTC`,
`MPLBACKEND=Agg`, a throwaway `MPLCONFIGDIR` and no bytecode written. They
do not run in the working tree but in a shadow of it: the directories that
hold declared outputs are real there, everything else is a link to the
original. `paperkit plot` then copies back the outputs whose bytes changed,
and only if every selected entry succeeded and produced all its outputs;
an unchanged figure is not rewritten. `paperkit plot --check` copies nothing
back: it reports each output as identical, different or not committed, exits
1 unless all are identical, and keeps the regenerated copy of each differing
file under `<output_dir>/plots-check/` for a look side by side.

Three things are reported next to the comparison. A file a script wrote
next to its outputs without declaring it, which stays out of the working
tree. A committed file with the extension of the outputs, in a directory
holding some, that no entry produces: usually a figure whose script was
dropped; `ignore` excuses it. Both are warnings, and fail `--strict`. An
output whose name appears in no source file is a note and nothing more.

A project that commits its figures wants a fixed `source_date_epoch`, an
epoch or a date. With `"git"`, the default, a script that dates its output
from `SOURCE_DATE_EPOCH` produces different bytes after every commit, and
`paperkit plot` says so.

`[checks] plots = true` runs the check on every `paperkit build` and
`paperkit check`. It is off by default because it adds the run time of the
scripts to every build.

Byte identity holds between machines of one architecture. numpy and
matplotlib ship different compiled code for x86_64 and arm64, and the last
bit of a floating-point result can differ; `[docker] platform` makes every
machine use the same one.

## [checks]

| Key | Type | Default | Meaning |
|---|---|---|---|
| `non_ascii` | bool | `true` | Flag non-ASCII characters in the sources |
| `trailing_whitespace` | bool | `true` | Flag lines ending in spaces |
| `final_newline` | bool | `true` | Require exactly one trailing newline per file |
| `font_embedding` | bool | `true` | Require every font in the PDF to be embedded |
| `no_type3` | bool | `true` | Also warn about Type 3 (bitmap) fonts |
| `overfull_boxes` | bool | `true` | Count overfull and underfull boxes |
| `unused_bib` | bool or table | `true` | Report bibliography entries nothing cites |
| `unreferenced_floats` | bool or table | `true` | Report figures, tables, listings and algorithms the text never refers to |
| `bibtex_tidy` | table | see below | Check the bibliography's formatting |
| `plots` | bool | `false` | Regenerate the `[plots]` figures and compare them with the committed ones |

`[checks.unused_bib]`:

| Key | Type | Default | Meaning |
|---|---|---|---|
| `enabled` | bool | `true` | Run the check |
| `ignore` | list | `[]` | Keys never reported, such as an entry staged for later |
| `draft_pass` | bool | `true` | Resolve targets outside this run with one draft LaTeX pass |

`[checks.unreferenced_floats]`:

| Key | Type | Default | Meaning |
|---|---|---|---|
| `enabled` | bool | `true` | Run the check |
| `ignore` | list | `[]` | Labels of floats never reported |
| `unlabelled` | bool | `true` | Also report captioned floats that have no label |

`[checks.bibtex_tidy]`:

| Key | Type | Default | Meaning |
|---|---|---|---|
| `enabled` | bool | `true` | Run the check |
| `version` | string | `"1.16.1"` | bibtex-tidy version installed in the image |
| `sort` | bool | `true` | Sort entries by key and fields within entries |

`sort` is the default for `paperkit bibtidy` as well, so the command and the
check never disagree about what a tidy file looks like; `--sort` and
`--no-sort` override it for one run.

What each check catches, and when it is skipped rather than run, is in
[checks.md](checks.md).

## [page_limits]

| Key | Type | Default | Meaning |
|---|---|---|---|
| `total` | integer | unset | Maximum pages in the PDF, references included |
| `before_refs` | integer | unset | Maximum pages of content before the references |
| `before_ack` | integer | unset | Maximum pages of content before the acknowledgments |
| `ack_counts_as_content` | bool | `false` | Count the acknowledgments as content |
| `refs_pattern` | regex | `(?i)\b(references\|bibliography)\b` | How the references heading is recognized |
| `ack_pattern` | regex | `(?i)acknowledg` | How the acknowledgments heading is recognized |

Without this table the pages are counted and reported, but nothing is flagged.
A section that starts mid-page counts that page against the budget, which is
how a programme chair counts it.

By default the references and the acknowledgments are both exempt and the
budget ends at whichever comes first. Venues that exempt only the references,
which is most ACM and USENIX calls, want `ack_counts_as_content = true`.

The patterns only matter for a paper whose headings are in another language or
worded unusually, for instance `refs_pattern = "(?i)\\b(references|literatur)\\b"`.

### Several targets

The limits above are those of the first target, the first name in `[project]
main`: the paper. A supplementary file or a preprint built next to it has no
limit, and its pages are counted and reported all the same. `targets` gives
another target a rule of its own, in a table named after it:

```toml
[project]
main = ["paper", "supplementary", "preprint"]

[page_limits]                        # the paper
before_refs = 12
ack_counts_as_content = true

[page_limits.targets.supplementary]  # only if the venue limits it
total = 20
```

Here `preprint` has no limit. A target's table takes `total`, `before_refs`
and `before_ack` and does not inherit them from `[page_limits]`. It does
inherit `ack_counts_as_content` and the two patterns, and may set them. An
unknown key or a name that is not a target is an error. The first target can
have a table too, which then replaces the limits of `[page_limits]` for it.

### Stages

A venue often allows more pages after acceptance. A stage holds the limits
of such a moment, laid over the tables above:

```toml
[project]
stage = "camera-ready"               # added once the paper is accepted

[page_limits]
before_refs = 12

[page_limits.stages.camera-ready]
before_refs = 14
```

Without `stage` the plain tables apply. A stage changes only the keys it
sets and keeps the rest, per-target tables included, and it can carry its
own `targets` tables. The name is free; it must be one that has a table, so
a misspelled stage is an error and never a silent return to the other
limits. `paperkit build --stage NAME` and `paperkit check --stage NAME`
select a stage for one run, over the file. The Pages row starts with the
name of the stage in use.

The stage moves the page limits and nothing else: the class options and the
author block of the final version stay in the sources.

## [zip]

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | string | the first main | Archive base name: `<name>-sources.zip` |
| `include` | list | `[]` | Glob patterns to archive, relative to the root |
| `exclude` | list | `["*.aux", "*.log", "*.out", "*.blg", "*.bbl"]` | Basename patterns dropped from the result |
| `include_bbl` | bool | `false` | Also ship each included main's compiled bibliography |

`{main}` in an include pattern expands once per target, so `"{main}.tex"`
covers every main of the project. `exclude` matches basenames, not paths.

`include_bbl` copies `<output_dir>/<main>/<main>.bbl` next to that main's
`.tex` in the archive, for publishers who compile the sources without running
BibTeX. It ignores `exclude`, so the default `*.bbl` entry does not undo it. A
missing `.bbl` is an error that leaves the previous archive untouched, and a
`.bbl` older than its sources is a warning.

Archives are reproducible: entry timestamps come from the build timestamp
rather than the files' mtimes, which git does not preserve, so the same
sources zip to the same bytes on another machine.

## [profile]

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | string | `"acm"` | `base`, `acm`, `ieee`, `lncs`, `usenix`, `typst`, `typst-acm` or `typst-ieee` |

A profile carries what a venue's document class implies for a project, as
defaults laid underneath the file: a key the file sets wins, and a list the
file sets replaces the profile's list rather than merging with it.

| Profile | Sets, unless the file does |
|---|---|
| `base` | `[zip] include = ["{main}.tex", "content/**/*.tex", "**/*.bib", "*.sty"]` |
| `acm` | base's list plus `acmart.cls` and `ACM-Reference-Format.bst`; `[zip] include_bbl = true`; `[build] passes = 4`; `[page_limits] ack_counts_as_content = true` |
| `ieee` | base's list plus `IEEEtran.cls` and `IEEEtran.bst`; `[zip] include_bbl = true` |
| `lncs` | base's list plus `llncs.cls` and `splncs04.bst`; `[zip] include_bbl = true` |
| `usenix` | `[page_limits] ack_counts_as_content = true` |
| `typst` | `[zip] include = ["{main}.typ", "**/*.typ", "**/*.bib", "**/*.yml", "**/*.yaml", "fonts/**"]`, `include_bbl = false` |
| `typst-ieee` | as `typst`; installs `fonts-texgyre` in the image for `charged-ieee` |
| `typst-acm` | as `typst`; `[page_limits] ack_counts_as_content = true` |

The reasoning: ACM's TAPS, IEEE's PDF eXpress and Springer's LNCS pipeline
all compile the submitted sources without running BibTeX, so the archive must carry the `.bbl`, and a
project that pins its own copy of the class or style file must ship it, while
a pattern matching no file is simply skipped. The fourth pass lets acmart's
`pbalance` balance the last page. ACM and USENIX calls state the page limit
as "N pages, not including references", so the acknowledgments sit inside
the budget; IEEE and LNCS page rules vary by conference, so those profiles
leave `[page_limits]` alone. USENIX submission is a PDF and its style file
ships with the template, not TeX Live, so the `usenix` profile has nothing
to add to the archive beyond base's `*.sty`.

Because `acm`, `ieee` and `lncs` default `include_bbl` to true, `paperkit zip` in such
a project needs a build first, or `--no-bbl`.

`paperkit init --profile NAME` writes these values out explicitly, so the
generated file shows what a build will do rather than hiding it behind the
profile name.

## A complete example

The projects under [examples/](../examples/) are complete configurations with
the reason for each key written next to it, one per profile. The one below
is the shape of them.

```toml
[project]
main = "paper"
content_dirs = ["content", "figures"]
bib = "content/references.bib"

[build]
engine = "pdflatex"
passes = 3
shell_escape = true
bibtex = true
output_dir = "out"
source_date_epoch = "git"

[docker]
base_image = "ubuntu:26.04"
image_name = "mypaper-builder"

[texlive]
source = "upstream"
snapshot = "2026-12-14"
tlpdb_sha512 = "b285daa3..."
scheme = "small"
collections = ["latexextra", "fontsrecommended", "fontsextra", "publishers"]

[checks]
non_ascii = true
bibtex_tidy = { enabled = true, version = "1.16.1", sort = true }

[checks.unused_bib]
ignore = ["staged_for_the_journal_version"]

[page_limits]
before_refs = 12
ack_counts_as_content = true

[zip]
include = ["{main}.tex", "content/**/*.tex", "content/references.bib", "figures/*.pdf"]
include_bbl = true

[profile]
name = "acm"
```
