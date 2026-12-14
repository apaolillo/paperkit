# Qualification of the external tools

paperkit drives tools it does not own: bibtex-tidy, Typst, uv, the poppler
utilities, TeX Live. It pins their versions, and it makes assumptions about
their behaviour: that a formatter rewrites the file it is given, that a
duplicate is reported on a line of a known shape, that a failure has a
non-zero exit status. An assumption nobody wrote down is one a new version
breaks without anyone noticing.

This directory writes them down as tests, run against the real tools. They
are not unit tests of paperkit, which never run an external tool: a failure
here means *the tool* does not behave as paperkit assumes, at the version
under test.

```bash
./scripts/qualify.sh --docker                        # the pinned versions, in paperkit's image
./scripts/qualify.sh --docker --bibtex-tidy 1.16.0   # a candidate version, in the same image
./scripts/qualify.sh --docker --bibtex-tidy latest   # whatever upstream released last
./scripts/qualify.sh                                 # the tools installed on this host
```

The Docker form builds the image with `paperkit image` from
`qualification/image/.paperkit.toml`, the default LaTeX image the fixture
papers build in, and runs the suite in a container without a terminal, as a
CI job would. The suite uses `unittest` from the
standard library, since the image has paperkit and its tools but no test
framework.

## What a suite states

Three kinds of statement, kept apart by name:

- **Behaviour paperkit depends on.** For bibtex-tidy: the exact output for
  paperkit's arguments on an input chosen for its corner cases (golden files,
  one sorted and one not), that tidying twice changes nothing more, the shape
  of the duplicate reports, the exit status on a file it cannot parse.
- **Known defects** (`test_known_defect_*`), asserted in both directions:
  present at the versions that have them, absent at the others. The day a
  version fixes one, the suite says which workaround became unnecessary.
- **Hazards** (`test_hazard_*`): things the tool does that paperkit does not
  want and cannot prevent, pinned so that a change either way is noticed.

## The pins, and how one moves

| Tool | Pinned by | Qualified by |
|---|---|---|
| bibtex-tidy | `bibtidy.KNOWN_GOOD_VERSION` | `qualification/bibtex_tidy` |
| Typst | `typst.KNOWN_GOOD_VERSION`, `KNOWN_GOOD_SHA256` | the Typst fixtures and examples (`scripts/build_fixtures.sh --docker`) |
| uv | `plots.KNOWN_GOOD_UV`, `KNOWN_GOOD_UV_SHA256` | `examples/usenix`, whose build regenerates a figure and compares its bytes |
| TeX Live | `texlive.KNOWN_GOOD_SNAPSHOT`, `KNOWN_GOOD_TLPDB_SHA512` | the LaTeX fixtures and examples |

A project can override each in its `.paperkit.toml`; these are what a new
project gets and what paperkit's own image builds use.

A pin moves on purpose, never because something newer exists:

1. **Read what changed** upstream between the pin and the candidate.
2. **Run the suite against the candidate**:
   `./scripts/qualify.sh --docker --bibtex-tidy X.Y.Z`. Every failure is a
   difference in behaviour; read each one. A `known_defect` test that fails
   means a defect was fixed or a new version has it: update the test and, if
   a workaround in paperkit became unnecessary, say so there.
3. **Decide.** A change in the golden files is a change in what every user's
   bibliography looks like after `paperkit bibtidy`, and makes files that
   were tidy untidy: it needs a line in the CHANGELOG under Changed, or it is
   a reason not to bump. A candidate that fails a behaviour test is not
   qualified; record it in the version table below with the reason, so the
   question is not asked again at the next release.
4. **Move the pin**: the one constant, then `REGENERATE=1
   ./scripts/qualify.sh --docker` if the golden files change, and review
   that diff like code.
5. **Run everything**: `./scripts/all_checks.sh`, `./scripts/qualify.sh
   --docker`, `./scripts/build_fixtures.sh --docker`.

The `qualify` workflow does step 2 by itself every week, for whatever
upstream released last: its `latest` job is a canary, reported in the run's
summary and allowed to fail, so a candidate that does not qualify never
turns `main` red. Its `pinned` job is the gate, and must pass.

A tool without a suite here is qualified only by the fixture builds, which
show that clean papers stay clean and nothing more. When a tool surprises
paperkit, the fix comes with a test in this directory that states what was
assumed.

## BibTeX, as the judge of syntax

`paperkit bibtidy` and the tidy check ask BibTeX whether a bibliography can
be read before a formatter touches it. `bibtex/` states what that rests on:
the wording of an error in the log (`<what>---line N of file <name>`), that
warnings do not show in the exit status, that a repeated key is an error to
BibTeX (and not a syntax error to paperkit), and that the two malformed
files of the bibtex-tidy suite are both refused, with their line.

## bibtex-tidy

`bibtex_tidy/input.bib` is the corner-case input: quoted and braced values,
a `@string` macro and a month, LaTeX escapes, a URL with an underscore, a
title already double-braced, an entry on one line, an empty field, a comment.
`bibtex_tidy/golden/` holds what the pinned version makes of it.

What the suite found when it was written, at 1.14.0, and what became of it
at the current pin:

| Finding | Kind | paperkit's answer |
|---|---|---|
| Without a terminal on stdin the tool exits 0 and does nothing ([#489](https://github.com/FlamingTempura/bibtex-tidy/issues/489)); fixed in 1.16.0 | known defect | `paperkit.bibtidy` gives it a pseudo-terminal, and never takes a silent run for an answer. Not needed at the current pin, and kept: a project may pin an older version |
| An entry that is never closed: exit 1, file untouched | behaviour | the check reports the tool's error |
| A value whose brace is never closed can swallow the next entry: exit 0, one entry fewer. At 1.14.0 the lost entry stays as text inside a title; since 1.15 it is gone altogether | hazard | BibTeX reads the file first and refuses it; where there is no BibTeX, the count of entry keys before and after restores the file |
| Sorting by key can move a `@string` definition after an entry that uses it; BibTeX then drops the value | hazard | paperkit compares the file before and after, restores it, and says to tidy without sorting; the check reports a file already in that state |

And about the versions after the pin:

| Version | Status | Why |
|---|---|---|
| 1.14.0 | qualified, the pin until paperkit 0.2.0 | |
| 1.15.1 | not qualified | `--curly` braces `@string` references (`booktitle = venue` becomes `{venue}`), replacing every abbreviated venue by the abbreviation's name |
| 1.16.0 | not qualified | the same; it does fix #489 |
| 1.16.1 | qualified, pinned | fixes the `@string` references; the golden files are unchanged from 1.14.0 |

What 1.16.1 does differently from 1.14.0, apart from the defect it fixes,
found by tidying 56 real bibliographies (1736 entries) with both, sorted
and unsorted: 105 of 112 results are byte-identical, and the seven others
differ in three ways, none of them a loss.

- A number with a leading zero is braced (`number = 04` becomes `{04}`),
  as plain numbers already were. Stated in the suite.
- When sorting, a comment block between entries lands in another place: it
  now stays with its neighbours as text and is not attached to the entry
  that followed it.
- Duplicates are reported on stderr (since 1.15), and a pair may be named
  in the other order. paperkit reads both streams.

The first two make a file that was tidy under 1.14.0 untidy under 1.16.1,
hence the line under Changed in the CHANGELOG for the release that moved
the pin.
