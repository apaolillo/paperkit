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
"""

import contextlib
import os
import subprocess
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
