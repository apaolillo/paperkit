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
`qualification/image/.paperkit.toml` and runs the suite in a container
without a terminal, as a CI job would. The suite uses `unittest` from the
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

## bibtex-tidy

`bibtex_tidy/input.bib` is the corner-case input: quoted and braced values,
a `@string` macro and a month, LaTeX escapes, a URL with an underscore, a
title already double-braced, an entry on one line, an empty field, a comment.
`bibtex_tidy/golden/` holds what the pinned version makes of it.

What the suite found when it was written, at 1.14.0:

| Finding | Kind | paperkit's answer |
|---|---|---|
| Without a terminal on stdin the tool exits 0 and does nothing ([#489](https://github.com/FlamingTempura/bibtex-tidy/issues/489)); fixed in 1.16.0 | known defect | `paperkit.bibtidy` gives it a pseudo-terminal, and never takes a silent run for an answer |
| An entry that is never closed: exit 1, file untouched | behaviour | the check reports the tool's error |
| A value whose brace is never closed can swallow the next entry: exit 0, one entry fewer | hazard | none yet; the exit status proves nothing |
| Sorting by key can move a `@string` definition after an entry that uses it; BibTeX then drops the value | hazard | none yet; `sort = false` avoids it |

And about the versions after the pin:

| Version | Status | Why |
|---|---|---|
| 1.14.0 | qualified, pinned | |
| 1.15.1 | not qualified | `--curly` braces `@string` references (`booktitle = venue` becomes `{venue}`), replacing every abbreviated venue by the abbreviation's name |
| 1.16.0 | not qualified | the same; it does fix #489 |

Both later versions also moved the duplicate reports from stdout to stderr,
which paperkit now reads from either.
