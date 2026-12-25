# Changelog

All notable changes to paperkit will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- A "Floats" check: a figure, table, listing or algorithm that the text of
  its target never refers to is a warning, and so is a captioned float
  with no label. The floats are read from the build (the `.aux`, or
  `typst query`), the references from the sources the target inputs; any
  command taking the label counts, a range such as `\ref{fig:a}
  to~\ref{fig:d}` covers the floats inside it, and a float is referenced
  when one of its sub-floats is. `[checks] unreferenced_floats` switches it
  off, or as a table takes `ignore` (labels) and `unlabelled`.

### Changed

- The "Floats" check is on by default, so a project that builds with
  `--strict` can fail after upgrading until its unreferenced floats are
  referenced, removed or listed in `[checks.unreferenced_floats] ignore`.
  A project of slides, where captioned figures are rarely referred to, may
  prefer `unreferenced_floats = false`.

### Fixed

- A LuaLaTeX build failed with luaotfload's "no writeable cache path" on
  any host whose user id is not 1000. The container runs with the host's
  user id, which the image does not know, so its home directory was `/`,
  and only the id of the base image's own user had one it could write. The
  image now ends with a home directory that any user id can write
  (`/home/paperkit`), the same on every host. Images are rebuilt by the
  next build.

## [0.3.0] - 2026-12-14

### Changed

- The bibtex-tidy that a new project pins, and that a project without a
  `[checks] bibtex_tidy.version` gets, is 1.16.1 (was 1.14.0). A project
  that names its version, as every file written by `paperkit init` does,
  keeps it. Tidied with the paperkit arguments, 56 real bibliographies come
  out the same from both versions but for two details, which can make a
  tidy file read as not tidy until `paperkit bibtidy` is run once: a number
  with a leading zero is now braced (`number = {04}`), and with sorting a
  comment block between entries may land elsewhere. 1.15.1 and 1.16.0 are
  not qualified and should be avoided: they replace `@string` references by
  braced text.
- `paperkit init` pins the TeX Live snapshot of 2026-12-14, and the uv that
  builds a `[plots]` environment is 0.13.15 unless the project names
  another. A project with `[plots]` and no `uv` key rebuilds that layer of
  its image once; its figures do not change, since the interpreter and the
  packages are the project's own pins.
- In a project with several targets, `[page_limits]` now applies to the
  first target only. It used to apply to every target, so a supplementary
  file or a preprint was flagged against the paper's limit, and failed a
  `--strict` build. Such a target now shows its page counts with `no limit`.
  A project whose limited paper is not its first target must list it first,
  or give it a table of its own (see Added). Projects with one target are
  unaffected.
- A build with no timestamp to pin itself to (`[build] source_date_epoch =
  "git"`, no git repository and no `SOURCE_DATE_EPOCH`) now reports a
  `Source date` warning instead of a dim line above the report, so
  `--strict` exits 1 on a PDF that is not byte-reproducible. A job running
  inside the image is where this happens: export `SOURCE_DATE_EPOCH` there,
  or set a fixed date.

### Added

- `[page_limits.targets.NAME]` gives one target its own page limits, for a
  venue that also limits the supplementary material. The table holds its
  own `total`, `before_refs` and `before_ack`, and inherits how the sections
  are detected.
- Page limits per stage: `[page_limits.stages.NAME]` holds the limits of
  another moment of the paper's life, typically the camera-ready version,
  laid over `[page_limits]`. `[project] stage` selects one, `paperkit build
  --stage NAME` and `paperkit check --stage NAME` select one for a run, and
  the Pages row names it. A stage without a table is an error.
- `paperkit image` builds the project's Docker image and stops there, for a
  pipeline whose first job builds and pushes the image and whose second job
  runs in it. `-q` prints the image tag and nothing else on stdout, with
  the build's output on stderr under `-v`; `--dockerfile` prints the
  Dockerfile without building; `--no-cache` and `--pull` are passed to
  `docker build`. `docs/ci.md` has the pipeline, in one job and in two.
- `-v` now shows each command paperkit runs on the paper, as a line that can
  be pasted into `paperkit shell`: the engine passes, bibtex or biber,
  `typst compile` and the citation query, the plot scripts with their
  arguments and environment (and their output, which used to appear only on
  failure), bibtex-tidy and the PDF tools of the checks. It used to stop at
  the container's edge, showing the Docker commands only; it now follows the
  build into the container and into the workers of a parallel build.
- `paperkit shell` hands the build timestamp to the container, so a build
  started by hand in the shell is pinned like one started from outside.
- `paperkit plot` and a `[plots]` section: a project declares the exact
  CPython, a requirements file of exact pins and the script runs that
  produce its figures, and every machine regenerates the same bytes. The
  environment is a layer of the project's image, made by a uv pinned by
  version and checksum that installs the declared CPython itself, with the
  packages installed without dependency resolution and then checked for
  completeness; `--no-docker` uses a uv environment on the host and refuses
  to run without uv. Scripts run in a shadow of the project with
  `SOURCE_DATE_EPOCH` from `[build] source_date_epoch`; figures whose bytes
  changed are copied back, all or none. `paperkit plot --check` compares a
  regeneration with the committed files, keeps the differing copies under
  the build directory, and exits 1 on a difference. `[checks] plots = true`
  runs it on every build. Leftover figures no entry produces are reported.
- `[docker] platform` builds and runs the image for one platform on every
  machine, for authors on different architectures who need identical bytes.

### Fixed

- The last line of a build or check of several targets no longer says "All
  N project(s) clean", in green, when targets built with a check in the
  error state and none had a warning. It also said "see warnings" when
  errors sat next to warnings, or when only the bibliography or the plots
  had an error. It now says "N project(s) built, with errors", in red, and
  is derived from the same result as the exit status, which was already 1.
- `paperkit bibtidy` no longer hands a malformed bibliography to the
  formatter. bibtex-tidy rewrites some malformed files with an entry missing
  and reports success, so BibTeX now reads the file first: on a syntax error
  the command stops, names the line and leaves the file untouched (`--force`
  tidies anyway), and the tidy check reports the error instead of comparing
  formats. Where there is no BibTeX, as in a Typst image, nothing changes.
- `paperkit bibtidy` restores the bibliography when tidying would change
  what it says and not only how it looks: an entry gone, or a `@string`
  definition moved behind an entry that uses it, which sorting by key does
  and which makes BibTeX leave the field empty. The tidy check reports
  both, including a file already left in that state by an earlier run.
- The bibtex-tidy check no longer reports an untidy bibliography as tidy
  where there is no terminal, such as a CI job running inside the image.
  bibtex-tidy before 1.16.0 exits 0 without a word and without touching the
  file when its standard input is not a terminal, and an unchanged file read
  as a clean one. paperkit now gives the tool a pseudo-terminal, and a run
  that printed nothing is reported as skipped by the check and as an error
  by `paperkit bibtidy`, never as success.
- The bibtex-tidy check reports a bibliography the tool cannot parse (an
  entry never closed, for one) with the tool's error, instead of calling
  the untouched file tidy.
- Duplicate entries are found whichever stream bibtex-tidy reports them
  on: it moved them from stdout to stderr in 1.15, where paperkit did not
  look, so a project pinning a newer bibtex-tidy lost the warning.
- A paperkit installed from a git URL, a directory or a file now puts its
  own code in the image. It used to install its version number from PyPI,
  so unreleased code carrying the last release's number ran an older
  paperkit inside the container, which failed on anything new (`No such
  command 'plot'`). Only an install from a package index is repeated by
  version.

## [0.2.0] - 2026-10-25

### Changed

- `paperkit build` and `paperkit check` now exit 1 when the report says the
  build has errors, matching the verdict they print; previously a build that
  produced a PDF exited 0 however many errors the log held, and `check` always
  exited 0. Warnings and skipped checks still exit 0, and a page-limit overrun
  stays advisory.

- A `[profile] name` that matches no profile is now an error naming the
  known ones; it used to fall back silently to `base`.
- Profiles now carry configuration defaults, applied underneath
  `.paperkit.toml`. `acm` ships `acmart.cls`, `ACM-Reference-Format.bst` and
  the compiled `.bbl` in the archive, builds with four passes, and counts the
  acknowledgments as content; `base` ships the main files, `content/`, every
  `.bib` and `*.sty` where the archive used to be empty without `[zip]
  include`. A key the file sets still wins.

### Added

- `examples/`: a complete project per profile, LaTeX and Typst, each with a
  commented `.paperkit.toml` and a README saying what it shows and what to
  change for your own paper. Built through the images in CI and held to
  `--strict`.
- Typst support: `[build] engine = "typst"` builds `<main>.typ` in an image
  without TeX Live, around a Typst release pinned by version and checksum
  (`[typst] version`, or `build_from_source` for a cargo build). Typst's
  diagnostics are the log, `typst query` supplies the citations for the
  unused-entry check (Hayagriva `.yml` bibliographies included), the
  toolchain check compares the compiler with the pin, and the archive is the
  exact set of files the compilation read. Fonts come from the project
  (`[typst] fonts`) and the image, never from the machine; Universe packages
  declared in `[typst] packages` are fetched when the image is built, and an
  undeclared import is reported. `paperkit init --typst`, and `typst`,
  `typst-acm` and `typst-ieee` profiles for Universe's templates.
- `--strict` on `paperkit build` and `paperkit check`: warnings, skipped
  checks and page-limit overruns then fail the run too.
- `ieee` and `lncs` profiles, for the IEEEtran and llncs classes: each ships
  its class and style files and the compiled `.bbl`, since PDF eXpress and
  Springer's pipeline both compile without running BibTeX. A `usenix` profile
  counts the acknowledgments as content, as USENIX calls state their limits.
  `paperkit init --profile NAME` validates the name and writes the profile's
  defaults into the generated file.

### Fixed

- The image built from the base image's TeX Live packages now includes
  `cm-super`, which Debian ships apart from them. Without it any text in
  the T1 encoding was set in bitmap fonts, and the Type 3 check reported
  the image's own fonts.
- The bibtex-tidy check named `references.bib` whatever the configured
  bibliography was called.
- A configuration error (an unknown `[texlive]` key, a bad snapshot date, a
  glob matching no file, ...) is reported as a one-line message with exit
  status 1 instead of a Python traceback.

## [0.1.0] - 2026-10-24

First public release.

### Added

- `paperkit build`: LaTeX builds with pdflatex, lualatex or xelatex and
  bibtex or biber, in a Docker image composed from `.paperkit.toml` (via
  pythainer) or on the host. Several build targets per project, built in
  parallel, or selected by name.
- `[texlive] source = "upstream"`: install TeX Live from a dated tlnet
  snapshot (or a closed release's final repository) so every image rebuild
  gets the same package set, optionally pinned by the snapshot's package
  database checksum.
- `paperkit check`: pre-submission checks on the build output, run in the
  image by default: LaTeX and bibliography log errors, overfull boxes, font
  embedding and Type 3 fonts, non-ASCII characters, trailing whitespace,
  final newlines, unused bibliography entries (per bib file, across every
  target using it), bibtex-tidy, and the toolchain that built the PDF.
- Page counts and limits: total pages and pages before references and
  acknowledgments, checked against `[page_limits]`. Both sections are exempt
  by default; `ack_counts_as_content = true` counts the acknowledgments as
  content, as at venues that exempt only the references.
- `paperkit bibtidy`: run bibtex-tidy on the bibliography in place.
  `--sort` / `--no-sort` chooses whether entries and fields are reordered;
  `[checks] bibtex_tidy.sort` sets the default for the command and the
  tidiness check alike.
- Byte-reproducible builds: every engine, bibtex and biber run is pinned to
  one timestamp (`SOURCE_DATE_EPOCH` and `FORCE_SOURCE_DATE`, forwarded into
  the container), which fixes the PDF dates and font subset tags, and the
  trailer id is pinned too where the toolchain does not derive it from that
  timestamp. `[build] source_date_epoch` takes an epoch, an ISO date, or
  "git" (default: HEAD's committer date), and the report shows the timestamp
  used. The submission archive is pinned to the same timestamp, so the same
  sources zip to the same bytes from a fresh clone.
- `paperkit zip`: submission archive with configurable include and exclude
  patterns. `[zip] include_bbl` (or `--bbl`) also ships each main's compiled
  bibliography next to its .tex, for publishers that compile the sources
  without running BibTeX; it refuses to build an archive whose .bbl is
  missing and warns when one is older than its sources.
- Plain-text title and abstract exported next to each PDF, for pasting into
  submission forms. `\input`/`\include` files are resolved in Python, so no
  extra tool is needed, and an export that cannot run says why.
- `paperkit shell`, `paperkit -V/--version`, and `base` and `acm` profiles.
- `paperkit init` pins a dated TeX Live snapshot that the release was tested
  against, so a new project is reproducible and `minted` works out of the box;
  `--texlive distro` keeps the base image's packages. `paperkit texlive-update`
  moves a project to the newest published snapshot (`--check` to only report),
  and is the only command that uses the network.
