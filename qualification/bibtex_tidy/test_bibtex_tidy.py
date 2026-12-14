# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""Qualification of bibtex-tidy: what paperkit relies on, stated as tests.

These run against the real tool, in the image, with no terminal, which is
how a CI job runs it. They are not unit tests of paperkit: a failure here
means the tool does not behave as paperkit assumes, at the version under
test. Three kinds of statement:

- behaviour paperkit depends on (the golden files, the duplicate lines);
- known defects of some versions, asserted both ways, so that the day a
  version fixes one the suite says which workaround became unnecessary;
- hazards: things the tool does that paperkit does not want, pinned so
  that a change in either direction is noticed.

Bumping the pinned version means making this file pass at the new version
and reading every difference in the golden files. See qualification/README.md.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from paperkit import bibtidy, checks
from paperkit.config import BibtexTidyConfig, load_config
from paperkit.profiles import BaseProfile

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "golden"
# The version the suite expects: paperkit's pin, or the candidate a canary
# run installed and named.
EXPECTED = os.environ.get("QUALIFY_BIBTEX_TIDY") or BibtexTidyConfig().version
# With REGENERATE=1 the golden files are rewritten from what the tool
# produces, for a reviewed bump; never in a normal run.
REGENERATE = os.environ.get("REGENERATE") == "1"


def tool_version() -> tuple[int, ...]:
    out = subprocess.run([bibtidy.TOOL, "--version"], capture_output=True, text=True).stdout
    return tuple(int(part) for part in out.strip().lstrip("v").split("."))


def raw(args: list[str], path: Path) -> subprocess.CompletedProcess[str]:
    """The tool as a CI job would run it: no terminal anywhere."""
    return subprocess.run(
        [bibtidy.TOOL, *args, str(path)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )


class BibtexTidy(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="qualify-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.version = tool_version()

    def copy(self, name: str) -> Path:
        target = self.tmp / name
        shutil.copy(HERE / name, target)
        return target

    def tidy(self, name: str, sort: bool = True) -> tuple[Path, bibtidy.TidyRun]:
        path = self.copy(name)
        return path, bibtidy.run(BaseProfile().bibtex_tidy_args(sort=sort), path)

    # ------------------------------------------------------------ the version

    def test_the_tool_is_the_version_under_qualification(self) -> None:
        self.assertEqual(
            ".".join(map(str, self.version)),
            EXPECTED,
            "the image holds another bibtex-tidy than the one being qualified",
        )

    def test_version_output_is_what_the_report_prints(self) -> None:
        out = subprocess.run([bibtidy.TOOL, "--version"], capture_output=True, text=True).stdout
        self.assertRegex(out.strip(), r"^v\d+\.\d+\.\d+$")

    # --------------------------------------------------- running without a tty

    def test_this_suite_runs_without_a_terminal(self) -> None:
        # Otherwise the two tests below prove nothing.
        self.assertFalse(sys.stdin.isatty(), "run the suite as CI does: no terminal on stdin")

    def test_paperkit_runner_tidies_without_a_terminal(self) -> None:
        path, run = self.tidy("input.bib")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertFalse(run.did_nothing)
        self.assertIn("Tidying...", run.stdout)
        self.assertIn("Done. Successfully tidied 4 entries.", run.stdout)
        self.assertNotEqual(path.read_text(), (HERE / "input.bib").read_text())

    def test_known_defect_silent_no_op_without_a_terminal(self) -> None:
        # https://github.com/FlamingTempura/bibtex-tidy/issues/489: before
        # 1.16.0 the bare tool exits 0, prints nothing and changes nothing
        # when stdin is not a terminal. paperkit.bibtidy works around it.
        path = self.copy("input.bib")
        run = raw(["--curly"], path)
        self.assertEqual(run.returncode, 0)
        changed = path.read_text() != (HERE / "input.bib").read_text()
        if self.version < (1, 16, 0):
            self.assertFalse(changed, "the defect is gone at this version: update the pin notes")
            self.assertEqual(run.stdout.strip(), "")
        else:
            self.assertTrue(changed, "the silent no-op is back")
            self.assertIn("Done.", run.stdout)

    # ---------------------------------------------------------------- output

    def _golden(self, name: str, sort: bool) -> None:
        path, run = self.tidy("input.bib", sort=sort)
        self.assertEqual(run.returncode, 0, run.stderr)
        golden = GOLDEN / name
        if REGENERATE:
            golden.write_text(path.read_text())
        self.assertEqual(path.read_text(), golden.read_text())

    def test_output_with_paperkit_arguments_sorted(self) -> None:
        self._golden("sorted.bib", sort=True)

    def test_output_with_paperkit_arguments_unsorted(self) -> None:
        self._golden("unsorted.bib", sort=False)

    def test_tidying_twice_changes_nothing_more(self) -> None:
        # What makes "unchanged after tidying" mean "tidy".
        for name, sort in (("sorted.bib", True), ("unsorted.bib", False)):
            path = self.tmp / name
            shutil.copy(GOLDEN / name, path)
            run = bibtidy.run(BaseProfile().bibtex_tidy_args(sort=sort), path)
            self.assertFalse(run.did_nothing)
            self.assertEqual(path.read_text(), (GOLDEN / name).read_text(), name)

    def test_what_the_arguments_are_counted_on_for(self) -> None:
        text = (GOLDEN / "sorted.bib").read_text()
        # --curly: quoted values become braced; a macro and a month stay bare.
        self.assertIn("author       = {Doe, Jane and Roe, Richard},", text)
        self.assertIn("booktitle    = osdi,", text)
        self.assertIn("month        = oct,", text)
        # --enclosing-braces=title: doubled, and not tripled when already so.
        self.assertIn("title        = {{No spaces at all}},", text)
        self.assertIn("title        = {{Already Double Braced}},", text)
        # --no-escape: LaTeX in a value is left exactly as written.
        self.assertIn(r"{{Escapes \& percent 50\% and an under_score in math $x_i$}}", text)
        self.assertIn(r"author       = {M{\"u}ller, Hans and O'Neil, Sin{\'e}ad},", text)
        self.assertIn("url          = {https://example.org/a_b?c=d&e=f#frag},", text)
        # --remove-empty-fields, --trailing-commas, and numbers get braces.
        self.assertNotIn("note", text)
        self.assertIn("doi          = {10.1000/zeta},\n}", text)
        self.assertIn("year         = {2024},", text)
        # Long values are not wrapped.
        self.assertRegex(text, r"abstract     = \{A long field .* by the author\},\n")
        # --sort=key: entries by key, the key's own case kept.
        keys = [line.split("{")[1].rstrip(",") for line in text.splitlines() if line[:1] == "@"]
        keys = [k for k in keys if not k.startswith("osdi")]
        self.assertEqual(keys, ["alpha2023", "beta2022", "Mixed_Case-key", "zeta2024"])

    def test_a_string_macro_stays_a_reference(self) -> None:
        # `booktitle = venue` names a @string; braced, it becomes the literal
        # word "venue". 1.15 and 1.16 brace it under --curly, which silently
        # replaces every abbreviated venue by its abbreviation's name: the
        # reason those versions are not qualified.
        path = self.tmp / "macro.bib"
        path.write_text(
            '@string{venue = "A Venue"}\n\n'
            '@misc{a,\n  booktitle = venue,\n  note = "In " # venue,\n  month = oct,\n}\n'
        )
        run = bibtidy.run(BaseProfile().bibtex_tidy_args(), path)
        self.assertEqual(run.returncode, 0, run.stderr)
        text = path.read_text()
        self.assertIn("booktitle    = venue,", text)
        self.assertIn("note         = {In } # venue,", text)
        self.assertIn("month        = oct,", text)
        self.assertNotIn("{venue}", text)

    def test_the_modify_flag_is_accepted(self) -> None:
        # Version 2 will require it to write the file; paperkit can pass it
        # as soon as every supported version takes it.
        path = self.copy("input.bib")
        run = bibtidy.run(["--modify", "--curly"], path)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotEqual(path.read_text(), (HERE / "input.bib").read_text())
        self.assertNotIn("NOTICE", run.stderr)

    # ------------------------------------------------------------ duplicates

    def test_duplicates_are_reported_in_the_form_paperkit_reads(self) -> None:
        path, run = self.tidy("duplicates.bib")
        self.assertEqual(
            run.duplicates,
            [
                "Duplicate detected. The citation key first has already been used.",
                "Duplicate detected. Entry second has an identical DOI to entry first.",
            ],
        )
        self.assertEqual(run.returncode, 0)  # reported, not an error
        # ... and reporting is all: no entry is merged or dropped.
        self.assertEqual(path.read_text().count("@misc{"), 3)

    def test_which_stream_carries_the_duplicates(self) -> None:
        # stdout up to 1.14, stderr since 1.15; paperkit reads both. Stated
        # here so that a third place does not go unnoticed.
        _, run = self.tidy("duplicates.bib")
        on_stdout = bibtidy.DUPLICATE_MARK in run.stdout
        on_stderr = bibtidy.DUPLICATE_MARK in run.stderr
        self.assertEqual(
            (on_stdout, on_stderr), (self.version < (1, 15, 0), self.version >= (1, 15, 0))
        )

    def test_a_number_with_a_leading_zero(self) -> None:
        # 1.14 braced plain numbers and left one with a leading zero bare
        # (`number = 04`); since 1.15 both are braced. Either is valid
        # BibTeX. Stated because it is what makes a file that was tidy
        # under the old pin untidy under the new one.
        path = self.tmp / "numbers.bib"
        path.write_text("@misc{a,\n  number = 04,\n  volume = 7,\n}\n")
        run = bibtidy.run(BaseProfile().bibtex_tidy_args(sort=False), path)
        self.assertEqual(run.returncode, 0, run.stderr)
        text = path.read_text()
        self.assertIn("volume       = {7},", text)
        wanted = "number       = 04," if self.version < (1, 15, 0) else "number       = {04},"
        self.assertIn(wanted, text)

    # --------------------------------------------------------------- hazards

    def test_hazard_sorting_can_move_a_string_after_its_use(self) -> None:
        # A @string definition travels with the entry that follows it. Sorted
        # by key, an entry using the string can land ahead of the definition,
        # and BibTeX then drops the value ("string name is undefined").
        path, _ = self.tidy("string_order.bib", sort=True)
        text = path.read_text()
        self.assertLess(
            text.index("@misc{alpha"),
            text.index("@string{venue"),
            "sorting now keeps @string ahead of its uses: the hazard note can go",
        )
        unsorted, _ = self.tidy("string_order.bib", sort=False)
        kept = unsorted.read_text()
        self.assertLess(kept.index("@string{venue"), kept.index("@misc{zeta"))

    def test_an_unterminated_entry_is_refused_and_the_file_kept(self) -> None:
        # What paperkit's check turns into a warning: exit 1, the error on
        # stderr with its position, and the file as it was.
        path, run = self.tidy("unterminated.bib")
        self.assertEqual(run.returncode, 1)
        self.assertRegex(run.error, r"Syntax Error.*Line \d+:\d+|Line \d+:\d+.*Syntax Error")
        self.assertEqual(path.read_text(), (HERE / "unterminated.bib").read_text())

    def test_hazard_an_unclosed_value_swallows_the_next_entry(self) -> None:
        # Not every malformed file is refused. A value whose brace is never
        # closed takes the following entry into itself when the braces
        # happen to balance further down: the tool exits 0, says it tidied,
        # and writes a file with one entry fewer. Its exit status is
        # therefore no evidence that nothing was lost.
        path, run = self.tidy("swallowed.bib")
        self.assertEqual(run.returncode, 0, "the tool now refuses this input: good news")
        self.assertIn("Successfully tidied 1 entries", run.stdout)
        text = path.read_text()
        self.assertEqual(text.count("\n@misc{") + text.startswith("@misc{"), 1)
        if self.version < (1, 15, 0):
            # Still there, as text inside a title.
            self.assertIn("misc{intact", text)
        else:
            # Gone altogether, and the title with it: the same loss, with
            # less left to notice it by.
            self.assertNotIn("intact", text)

    # --------------------------------------------------- through paperkit

    def _project(self, bib: str) -> Path:
        (self.tmp / "refs.bib").write_text(bib)
        (self.tmp / ".paperkit.toml").write_text(
            '[project]\nmain = "paper"\nbib = "refs.bib"\n\n[profile]\nname = "base"\n'
        )
        return self.tmp / ".paperkit.toml"

    def test_the_check_tells_tidy_from_untidy(self) -> None:
        config = load_config(self._project((HERE / "input.bib").read_text()))
        untidy = checks.check_bibtex_tidy(config)
        self.assertEqual(untidy.status, checks.CheckStatus.WARNING, untidy.messages)
        self.assertTrue(any("is not tidy" in m for m in untidy.messages))
        self.assertEqual((self.tmp / "refs.bib").read_text(), (HERE / "input.bib").read_text())

        config = load_config(self._project((GOLDEN / "sorted.bib").read_text()))
        tidy = checks.check_bibtex_tidy(config)
        self.assertEqual(tidy.status, checks.CheckStatus.CLEAN, tidy.messages)
        self.assertTrue(any("is tidy" in m for m in tidy.messages))

    def test_the_check_reports_a_file_nothing_can_read(self) -> None:
        # BibTeX is asked first where there is one, and then names the line;
        # without it the formatter's own refusal is what gets reported.
        config = load_config(self._project((HERE / "unterminated.bib").read_text()))
        result = checks.check_bibtex_tidy(config)
        self.assertEqual(result.status, checks.CheckStatus.WARNING, result.messages)
        if bibtidy.syntax_errors(HERE / "unterminated.bib") is None:
            self.assertTrue(any("could not read refs.bib" in m for m in result.messages))
            self.assertTrue(any("Syntax Error" in m for m in result.messages), result.messages)
        else:
            self.assertTrue(any("syntax error BibTeX stops at" in m for m in result.messages))
            self.assertTrue(any("line 5" in m for m in result.messages), result.messages)

    def _bibtidy(self, *flags: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["paperkit", "bibtidy", "--no-docker", *flags],
            cwd=self.tmp,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )

    def test_paperkit_restores_a_file_whose_string_sorting_would_move(self) -> None:
        # The answer to test_hazard_sorting_can_move_a_string_after_its_use:
        # the real tool does move it, and paperkit puts the file back.
        original = (HERE / "string_order.bib").read_text()
        self._project(original)
        run = self._bibtidy()
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("@string venue would end up after alpha", run.stdout + run.stderr)
        self.assertEqual((self.tmp / "refs.bib").read_text(), original)

        # Without sorting there is nothing to restore.
        unsorted = self._bibtidy("--no-sort")
        self.assertEqual(unsorted.returncode, 0, unsorted.stdout + unsorted.stderr)
        text = (self.tmp / "refs.bib").read_text()
        self.assertLess(text.index("@string{venue"), text.index("@misc{zeta"))
        self.assertEqual(bibtidy.strings_defined_late(text), [])

    def test_paperkit_refuses_the_file_the_tool_would_shorten(self) -> None:
        # The answer to test_hazard_an_unclosed_value_swallows_the_next_entry.
        # With BibTeX in the image the gate stops it; forced past the gate,
        # the comparison of keys still restores the file.
        original = (HERE / "swallowed.bib").read_text()
        self._project(original)
        run = self._bibtidy()
        self.assertEqual(run.returncode, 1)
        self.assertEqual((self.tmp / "refs.bib").read_text(), original)
        self.assertEqual(
            bibtidy.damage(original, self.tidy("swallowed.bib")[0].read_text()),
            ["1 entry(ies) would be lost: intact"],
        )

    def test_the_golden_files_are_no_damage(self) -> None:
        # The comparison must not cry wolf on an ordinary tidy.
        source = (HERE / "input.bib").read_text()
        for name in ("sorted.bib", "unsorted.bib"):
            self.assertEqual(bibtidy.damage(source, (GOLDEN / name).read_text()), [], name)

    def test_the_check_reports_duplicates(self) -> None:
        config = load_config(self._project((HERE / "duplicates.bib").read_text()))
        result = checks.check_bibtex_tidy(config)
        self.assertEqual(result.status, checks.CheckStatus.WARNING)
        self.assertTrue(any("citation key first" in m for m in result.messages), result.messages)


if __name__ == "__main__":
    unittest.main()
