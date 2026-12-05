# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""Qualification of BibTeX as the judge of a bibliography's syntax.

paperkit asks BibTeX before it lets a formatter touch a .bib file
(`paperkit.bibtidy.syntax_errors`): it runs `bibtex` on a scratch .aux that
cites everything and reads the errors from the .blg. That rests on how
BibTeX words an error and on what it does and does not call one, stated
here against the real program. The input files are the malformed ones of
the bibtex-tidy suite: the point of the gate is the cases the formatter
gets wrong.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from paperkit import bibtidy, checks
from paperkit.config import load_config

FILES = Path(__file__).resolve().parent.parent / "bibtex_tidy"


def blg_of(bib: Path) -> tuple[int, str]:
    """Exit status and log of BibTeX reading *bib*, as paperkit runs it."""
    with tempfile.TemporaryDirectory() as scratch:
        shutil.copyfile(bib, Path(scratch) / "check.bib")
        (Path(scratch) / "check.aux").write_text(
            "\\relax\n\\citation{*}\n\\bibstyle{plain}\n\\bibdata{check}\n"
        )
        proc = subprocess.run(["bibtex", "check"], cwd=scratch, capture_output=True, text=True)
        return proc.returncode, (Path(scratch) / "check.blg").read_text()


class BibTeX(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="qualify-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    # --------------------------------------------------------- what an error is

    def test_an_error_names_its_line_and_file(self) -> None:
        # The shape parse_blg_errors reads: "<what>---line N of file <name>".
        code, blg = blg_of(FILES / "unterminated.bib")
        self.assertEqual(code, 2)
        self.assertIn("I was expecting a `,' or a `}'---line 5 of file check.bib", blg)
        self.assertIn("(There was 1 error message)", blg)

    def test_a_sound_file_has_no_error_line(self) -> None:
        # Exit status 0, whether or not there are warnings (the hazard test
        # below has one); 2 with errors. paperkit reads the log either way.
        for name in ("input.bib", "string_order.bib", "golden/sorted.bib"):
            code, blg = blg_of(FILES / name)
            self.assertEqual(code, 0, f"{name}: {blg}")
            self.assertNotIn("---line", blg, name)
            self.assertNotIn("error message", blg, name)

    def test_a_repeated_key_is_an_error_to_bibtex(self) -> None:
        # ... which paperkit does not count as a syntax error: a formatter
        # handles such a file, and bibtex-tidy reports duplicates itself.
        code, blg = blg_of(FILES / "duplicates.bib")
        self.assertEqual(code, 2)
        self.assertIn("Repeated entry---line 6 of file check.bib", blg)
        self.assertEqual(bibtidy.parse_blg_errors(blg), [])

    # ------------------------------------------------------- through paperkit

    def test_paperkit_reads_the_errors(self) -> None:
        self.assertEqual(
            [str(e) for e in bibtidy.syntax_errors(FILES / "unterminated.bib") or []],
            ["line 5: I was expecting a `,' or a `}'"],
        )
        self.assertEqual(
            [str(e) for e in bibtidy.syntax_errors(FILES / "swallowed.bib") or []],
            ["line 4: Illegal end of database file"],
        )
        for name in ("input.bib", "duplicates.bib", "string_order.bib", "golden/unsorted.bib"):
            self.assertEqual(bibtidy.syntax_errors(FILES / name), [], name)

    def test_the_gate_catches_what_the_formatter_rewrites(self) -> None:
        # The case the gate exists for: bibtex-tidy takes swallowed.bib,
        # exits 0 and writes a file with one entry fewer
        # (test_hazard_an_unclosed_value_swallows_the_next_entry). BibTeX
        # refuses it, so the formatter never sees it.
        (self.tmp / "refs.bib").write_text((FILES / "swallowed.bib").read_text())
        (self.tmp / ".paperkit.toml").write_text(
            '[project]\nmain = "paper"\nbib = "refs.bib"\n\n[profile]\nname = "base"\n'
        )
        result = checks.check_bibtex_tidy(load_config(self.tmp / ".paperkit.toml"))
        self.assertEqual(result.status, checks.CheckStatus.WARNING, result.messages)
        self.assertIn("refs.bib has a syntax error BibTeX stops at; not tidied", result.messages)
        self.assertIn("  refs.bib, line 4: Illegal end of database file", result.messages)
        self.assertEqual((self.tmp / "refs.bib").read_text(), (FILES / "swallowed.bib").read_text())

    def test_nothing_is_left_next_to_the_bibliography(self) -> None:
        bib = self.tmp / "refs.bib"
        shutil.copyfile(FILES / "input.bib", bib)
        bibtidy.syntax_errors(bib)
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["refs.bib"])

    # ---------------------------------------------------------------- hazards

    def test_hazard_a_string_used_before_its_definition_is_only_a_warning(self) -> None:
        # What sorting can produce (bibtex-tidy's test_hazard_sorting_...):
        # BibTeX goes on, with a warning, and the field comes out empty. It
        # is not a syntax error, so the gate cannot be what catches it.
        bib = self.tmp / "moved.bib"
        bib.write_text(
            "@misc{alpha,\n  title = {{Uses it first}},\n  note = venue,\n}\n\n"
            '@string{venue = "A Venue"}\n'
        )
        code, blg = blg_of(bib)
        self.assertEqual(code, 0)
        self.assertIn('Warning--string name "venue" is undefined', blg)
        self.assertEqual(bibtidy.syntax_errors(bib), [])


if __name__ == "__main__":
    unittest.main()
