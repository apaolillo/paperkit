# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""Running bibtex-tidy so that its answer can be trusted.

bibtex-tidy before 1.16.0 decides what to do from whether its standard
input is a terminal: without one (a CI job, a pipe) it exits 0, prints
nothing and leaves the file as it was. For a check that compares the file
before and after, that reads as "tidy". Two defences, both needed since a
project pins its own bibtex-tidy version: the tool is given a terminal on
its standard input wherever one can be made, and a run that printed nothing
is reported as a run that did nothing, never as a clean one.

bibtex-tidy is also not a judge of syntax: of two kinds of malformed file
it refuses one and rewrites the other with an entry missing, exit 0 either
way it pleases. BibTeX is the judge, being what reads the file for the
paper, so it is asked first (`syntax_errors`), and the formatter only gets
a file BibTeX can read.
"""

import contextlib
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from paperkit import trace

TOOL = "bibtex-tidy"
# The release paperkit installs by default and writes into a new project:
# the newest one that passes qualification/bibtex_tidy. Not simply the
# newest: see the version table in qualification/README.md before moving it.
KNOWN_GOOD_VERSION = "1.14.0"
DUPLICATE_MARK = "DUPLICATE_ENTRY:"


@dataclass
class TidyRun:
    returncode: int
    stdout: str
    stderr: str

    @property
    def did_nothing(self) -> bool:
        """Exit 0 without a word: the tool did not process the file.

        A run that works always says so ("Tidying...", "Done."), whether or
        not it had anything to change.
        """
        return self.returncode == 0 and not self.stdout.strip()

    @property
    def duplicates(self) -> list[str]:
        """The duplicates the tool reported, one sentence each.

        Looked for on both streams: the tool printed them on stdout up to
        1.14 and prints them on stderr since 1.15.
        """
        lines = (self.stdout + "\n" + self.stderr).splitlines()
        return [
            line.replace(DUPLICATE_MARK, "", 1).strip() for line in lines if DUPLICATE_MARK in line
        ]

    @property
    def error(self) -> str:
        """The tool's own account of a failure: its last line naming an error."""
        lines = [line.strip() for line in self.stderr.splitlines() if line.strip()]
        named = [line for line in lines if "rror" in line]
        return (named or lines or [f"exit {self.returncode}"])[-1]


DID_NOTHING = (
    f"{TOOL} did nothing (exit 0, no output); versions before 1.16.0 need a "
    "terminal on their standard input and none could be provided here"
)


@contextlib.contextmanager
def _terminal() -> Iterator[int | None]:
    """A pseudo-terminal to hand to the tool as standard input, if the system has one."""
    try:
        master, slave = os.openpty()
    except OSError:
        yield None
        return
    try:
        yield slave
    finally:
        os.close(master)
        os.close(slave)


def command(args: list[str], path: Path) -> list[str]:
    return [TOOL, *args, str(path)]


def run(args: list[str], path: Path) -> TidyRun:
    """Tidy *path* in place with *args*."""
    cmd = command(args, path)
    trace.command(cmd)
    with _terminal() as stdin:
        proc = subprocess.run(cmd, stdin=stdin, capture_output=True, text=True)
    return TidyRun(proc.returncode, proc.stdout, proc.stderr)


# ------------------------------------------------------------- syntax gate

# An error in a .blg ends with where BibTeX stood: "...---line 5 of file x.bib".
_BLG_ERROR_RE = re.compile(r"^(?P<what>.+?)---line (?P<line>\d+) of file ")
# A key used twice is an error to BibTeX but no danger to a formatter, and
# bibtex-tidy reports duplicates itself.
_NOT_SYNTAX = ("Repeated entry",)


@dataclass(frozen=True)
class SyntaxError_:
    line: int
    message: str

    def __str__(self) -> str:
        return f"line {self.line}: {self.message}"


def parse_blg_errors(blg: str) -> list[SyntaxError_]:
    """The syntax errors in a BibTeX log; warnings and repeated keys are not."""
    errors = []
    for line in blg.splitlines():
        m = _BLG_ERROR_RE.match(line)
        if m and not m["what"].startswith(_NOT_SYNTAX):
            errors.append(SyntaxError_(int(m["line"]), m["what"].strip()))
    return errors


def _bibtex() -> str | None:
    return shutil.which("bibtex")


def syntax_errors(path: Path) -> list[SyntaxError_] | None:
    """What BibTeX objects to in the syntax of *path*; None when it cannot be asked.

    BibTeX reads a copy of the file through an .aux that cites everything,
    in a scratch directory: nothing of the project is touched, and no style
    of the project is needed (the entries are parsed before any style
    function runs on them). Without a `bibtex` to run, as in a Typst image,
    there is no answer, which is not the same as no error.
    """
    if _bibtex() is None:
        return None
    with tempfile.TemporaryDirectory(prefix="paperkit-bibsyntax-") as scratch:
        shutil.copyfile(path, Path(scratch) / "check.bib")
        (Path(scratch) / "check.aux").write_text(
            "\\relax\n\\citation{*}\n\\bibstyle{plain}\n\\bibdata{check}\n"
        )
        trace.command(["bibtex", "check"], cwd=scratch)
        subprocess.run(["bibtex", "check"], cwd=scratch, capture_output=True, text=True)
        blg = Path(scratch) / "check.blg"
        return parse_blg_errors(blg.read_text(errors="replace")) if blg.is_file() else None


# ------------------------------------------------------------ after the fact

# An entry starts a line: "@type{key,". Seen from here, a "@misc{..." that a
# malformed value swallowed is text inside a field, not an entry.
_ENTRY_RE = re.compile(r"^[ \t]*@(\w+)[ \t]*[{(][ \t]*([^,\s{}()]+)", re.MULTILINE)
_NOT_ENTRIES = {"string", "preamble", "comment"}
_STRING_DEF_RE = re.compile(r"^[ \t]*@string[ \t]*[{(][ \t]*([^\s=]+)[ \t]*=", re.M | re.I)


def entry_keys(text: str) -> Counter[str]:
    """How many entries carry each key (a duplicate key counts twice)."""
    return Counter(
        m.group(2) for m in _ENTRY_RE.finditer(text) if m.group(1).lower() not in _NOT_ENTRIES
    )


def strings_defined_late(text: str) -> list[tuple[str, str]]:
    """(@string name, key of the first entry using it) where the use comes first.

    BibTeX reads a file once, top to bottom: a macro used before its
    @string is undefined there, and the field comes out empty with only a
    warning. A use is the bare name as a field's value or a part of one
    joined with `#`.
    """
    late = []
    for definition in _STRING_DEF_RE.finditer(text):
        name = definition.group(1)
        use = re.search(
            rf"(?:=|\#)[ \t]*{re.escape(name)}[ \t]*(?=[,}}#]|\r?\n)",
            text[: definition.start()],
            re.IGNORECASE,
        )
        if use is None:
            continue
        entries = list(_ENTRY_RE.finditer(text[: use.start()]))
        late.append((name, entries[-1].group(2) if entries else "?"))
    return late


def damage(before: str, after: str) -> list[str]:
    """What tidying broke, comparing the file before and after: nothing, normally.

    A formatter may change how a bibliography looks and the order of its
    entries, not what it says. Two ways it can: entries that are gone, and
    a @string moved behind an entry that uses it (sorting does that, since
    a definition travels with the entry that follows it).
    """
    problems = []
    lost = entry_keys(before) - entry_keys(after)
    if lost:
        names = ", ".join(sorted(lost.elements()))
        problems.append(f"{sum(lost.values())} entry(ies) would be lost: {names}")
    was_late = set(strings_defined_late(before))
    for name, key in strings_defined_late(after):
        if (name, key) not in was_late:
            problems.append(
                f"@string {name} would end up after {key}, which uses it "
                "(BibTeX then leaves the field empty); tidy without sorting"
            )
    return problems
