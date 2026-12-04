# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""`-v`: show each command paperkit runs on the paper.

A line per tool, written so that it can be pasted into `paperkit shell`:
the variables paperkit adds, the directory when it is not the project's,
and the command. The switch is an environment variable rather than an
argument threaded through every function, because a build crosses process
boundaries twice: into the container, and into the workers that build
several targets in parallel.
"""

import os
import shlex
from collections.abc import Mapping, Sequence
from pathlib import Path

VERBOSE_VAR = "PAPERKIT_VERBOSE"

_DIM = "\033[2m"
_RESET = "\033[0m"


def enable() -> None:
    os.environ[VERBOSE_VAR] = "1"


def enabled() -> bool:
    return os.environ.get(VERBOSE_VAR) == "1"


def format_command(
    command: Sequence[str],
    env: Mapping[str, str] | None = None,
    cwd: Path | str | None = None,
) -> str:
    """The command as a shell line: `cd` first, then the variables, then the words."""
    words = [f"{name}={shlex.quote(value)}" for name, value in (env or {}).items()]
    line = " ".join([*words, shlex.join(command)])
    return f"cd {shlex.quote(str(cwd))} && {line}" if cwd else line


def command(
    command: Sequence[str],
    env: Mapping[str, str] | None = None,
    cwd: Path | str | None = None,
) -> None:
    """Print the command about to run, when -v is on.

    *env* is what paperkit adds to the environment for this command, not the
    whole of it; *cwd* only when the command does not run from the project.
    """
    if enabled():
        print(f"    {_DIM}$ {format_command(command, env, cwd)}{_RESET}")


def output(text: str) -> None:
    """Print what a tool said, indented under its command, when -v is on."""
    if enabled():
        for line in text.splitlines():
            print(f"    {_DIM}{line}{_RESET}")
