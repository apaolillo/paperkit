# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""Tests for -v: the commands paperkit runs are shown, and only then."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from paperkit import builder, cli, docker, plots, trace
from paperkit.config import PaperkitConfig, load_config


def _lines(capsys: pytest.CaptureFixture[str]) -> list[str]:
    """The traced commands, without the dim styling around them."""
    plain = re.sub(r"\x1b\[[0-9;]*m", "", capsys.readouterr().out)
    return [line.strip() for line in plain.splitlines() if "$ " in line]


def test_a_command_reads_as_a_shell_line() -> None:
    line = trace.format_command(
        ["pdflatex", "-jobname=paper", r"\pdftrailerid{ab}\input{paper.tex}"],
        {"SOURCE_DATE_EPOCH": "42", "NOTE": "two words"},
    )
    assert line == (
        "SOURCE_DATE_EPOCH=42 NOTE='two words' "
        r"pdflatex -jobname=paper '\pdftrailerid{ab}\input{paper.tex}'"
    )
    assert trace.format_command(["bibtex", "paper"], cwd="/paper/out/paper") == (
        "cd /paper/out/paper && bibtex paper"
    )


def test_nothing_is_printed_without_the_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert not trace.enabled()
    trace.command(["pdflatex", "paper.tex"])
    trace.output("some output")
    assert capsys.readouterr().out == ""


def test_the_flag_switches_it_on_for_child_processes() -> None:
    trace.enable()
    assert trace.enabled()
    # Workers and containers learn it from the environment.
    child = subprocess.run(
        [sys.executable, "-c", "from paperkit import trace; print(trace.enabled())"],
        capture_output=True,
        text=True,
    )
    assert child.stdout.strip() == "True"


def _no_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    done = subprocess.CompletedProcess([], 0, "", "")
    monkeypatch.setattr(builder.subprocess, "run", lambda *a, **k: done)


def test_the_latex_tools_are_shown_with_what_paperkit_adds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _no_tools(monkeypatch)
    trace.enable()
    out = tmp_path / "out" / "paper"
    env = {"SOURCE_DATE_EPOCH": "42", "FORCE_SOURCE_DATE": "1"}
    builder.run_latex("pdflatex", tmp_path / "paper.tex", out, shell_escape=False, env=env)
    builder.run_bibtex(out / "paper.aux", tmp_path, env)
    builder.run_biber("paper", out, tmp_path, env)
    latex, bibtex, biber = _lines(capsys)
    assert latex == (
        "$ SOURCE_DATE_EPOCH=42 FORCE_SOURCE_DATE=1 pdflatex -interaction=nonstopmode "
        f"-output-directory={out} {tmp_path / 'paper.tex'}"
    )
    # bibtex runs in the output directory, with the project on its search path.
    assert bibtex == (
        f"$ cd {out} && SOURCE_DATE_EPOCH=42 FORCE_SOURCE_DATE=1 BIBINPUTS={tmp_path}: bibtex paper"
    )
    assert biber.endswith(f"biber --output-directory={out} paper")


def test_the_typst_compile_is_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _no_tools(monkeypatch)
    trace.enable()
    (tmp_path / ".paperkit.toml").write_text(
        '[project]\nmain = "deck"\n[build]\nengine = "typst"\n'
    )
    config = load_config(tmp_path / ".paperkit.toml")
    builder.run_typst(config, "deck", tmp_path, {"SOURCE_DATE_EPOCH": "42"})
    (line,) = _lines(capsys)
    assert line.startswith("$ SOURCE_DATE_EPOCH=42 typst compile --root ")
    assert "--ignore-system-fonts" in line and line.endswith(f"{tmp_path / 'deck.pdf'}")


PLOTS = """\
[project]
main = "paper"
content_dirs = []

[build]
source_date_epoch = 1000000000

[plots]
python = "3.14.4"
requirements = "requirements.txt"

[[plots.entry]]
name = "one"
script = "make.py"
args = ["figures/one.pdf", "--height", "2"]
outputs = ["figures/one.pdf"]
env = { STYLE = "paper" }
"""


def _plot_project(tmp_path: Path) -> PaperkitConfig:
    (tmp_path / "figures").mkdir()
    (tmp_path / "requirements.txt").write_text("numpy==2.5.5\n")
    (tmp_path / "paper.tex").write_text("figures/one\n")
    (tmp_path / "make.py").write_text(
        "import sys, pathlib\npathlib.Path(sys.argv[1]).write_text('x')\nprint('sha256: abc')\n"
    )
    (tmp_path / ".paperkit.toml").write_text(PLOTS)
    return load_config(tmp_path / ".paperkit.toml")


def test_a_plot_script_is_shown_with_its_arguments_and_environment(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _plot_project(tmp_path)
    trace.enable()
    plots.run_plots(config, Path(sys.executable), check=True)
    (line,) = _lines(capsys)
    assert line.endswith(f"{sys.executable} -B make.py figures/one.pdf --height 2")
    for variable in ("SOURCE_DATE_EPOCH=1000000000", "PYTHONHASHSEED=0", "TZ=UTC", "STYLE=paper"):
        assert variable in line
    assert str(tmp_path) not in line  # a line to paste from the project root


def test_plot_shows_a_script_output_only_with_the_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _plot_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(plots, "find_python", lambda config, create=True: Path(sys.executable))
    quiet = CliRunner().invoke(cli.main, ["plot", "--no-docker", "--check"]).output
    assert "sha256: abc" not in quiet and "$ " not in quiet
    loud = CliRunner().invoke(cli.main, ["-v", "plot", "--no-docker", "--check"]).output
    assert "sha256: abc" in loud and "-B make.py figures/one.pdf" in loud


@pytest.mark.parametrize(
    ("args", "inner"),
    [
        (["build", "--strict"], "paperkit -v build --no-docker"),
        (["check"], "paperkit -v check --no-docker"),
        (["plot", "--check"], "paperkit -v plot --no-docker --check"),
        (["bibtidy"], "paperkit -v bibtidy --no-docker"),
    ],
)
def test_the_flag_follows_the_command_into_the_container(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str], inner: str
) -> None:
    _plot_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    commands: list[str] = []
    monkeypatch.setattr(docker, "build_image", lambda *a, **k: "tag")
    monkeypatch.setattr(
        docker, "run_in_docker", lambda config, command, **k: commands.append(command) or 0
    )
    assert CliRunner().invoke(cli.main, ["-v", *args]).exit_code == 0
    assert commands[0].startswith(inner)

    commands.clear()
    os.environ.pop(trace.VERBOSE_VAR)  # a new process starts without it
    assert CliRunner().invoke(cli.main, args).exit_code == 0
    assert commands[0].startswith("paperkit " + args[0]) and " -v " not in commands[0]
