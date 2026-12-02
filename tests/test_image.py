# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""Tests for `paperkit image` and for what a container is told about time.

No image is built here: the Docker build itself is replaced, and what is
checked is what paperkit asks of it and what reaches stdout.
"""

import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from paperkit import cli, docker, plots, reproducible
from paperkit.builder import BuildResult
from paperkit.checks import CheckStatus, check_source_date, run_all_checks
from paperkit.config import load_config

LATEX = '[project]\nmain = "paper"\n\n[docker]\nimage_name = "my-paper-builder"\n'
TYPST = '[build]\nengine = "typst"\n\n[docker]\nimage_name = "my-deck-builder"\n'


class _Builds:
    """Stands in for the Docker build: records the command, prints like it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, fail: bool = False) -> None:
        self.commands: list[list[str]] = []
        outer = self

        def build(builder: object) -> None:
            command = builder.get_build_commands(  # type: ignore[attr-defined]
                dockerfile_path="Dockerfile", docker_build_dir="."
            )
            outer.commands.append(command)
            print("[SHELL] docker build ...")  # what pythainer prints on stdout
            if fail:
                import subprocess

                raise subprocess.CalledProcessError(1, command)

        monkeypatch.setattr(docker.UbuntuDockerBuilder, "build", build)
        monkeypatch.setattr(
            docker.UbuntuDockerBuilder,
            "get_build_commands",
            lambda self, **kwargs: ["docker", "build", "--file", "Dockerfile", "--tag=t", "."],
        )


def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config: str = LATEX) -> None:
    (tmp_path / ".paperkit.toml").write_text(config)
    monkeypatch.chdir(tmp_path)


def _invoke(*args: str) -> tuple[int, str, str]:
    result = CliRunner().invoke(cli.main, list(args))
    return result.exit_code, result.stdout, result.stderr


def test_image_builds_and_names_the_tag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _project(tmp_path, monkeypatch)
    builds = _Builds(monkeypatch)
    code, out, _ = _invoke("image")
    assert code == 0
    assert len(builds.commands) == 1
    assert "Building Docker image" in out
    assert out.rstrip().endswith("my-paper-builder")
    assert "[SHELL]" not in out  # the build is quiet without -v


def test_quiet_prints_the_tag_and_nothing_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, monkeypatch)
    _Builds(monkeypatch)
    code, out, _ = _invoke("image", "-q")
    assert (code, out) == (0, "my-paper-builder\n")


def test_quiet_and_verbose_keep_stdout_for_the_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `docker tag "$(paperkit -v image -q)" ...` must still capture the tag
    # alone: the build's own output goes to stderr.
    _project(tmp_path, monkeypatch)
    _Builds(monkeypatch)
    code, out, err = _invoke("-v", "image", "-q")
    assert (code, out) == (0, "my-paper-builder\n")
    assert "[SHELL] docker build" in err


def test_verbose_without_quiet_shows_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, monkeypatch)
    _Builds(monkeypatch)
    _, out, _ = _invoke("-v", "image")
    assert "[SHELL] docker build" in out


def test_typst_projects_build_their_own_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, monkeypatch, TYPST)
    _Builds(monkeypatch)
    assert _invoke("image", "-q")[1] == "my-deck-builder\n"


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ((), []),
        (("--no-cache",), ["--no-cache"]),
        (("--pull",), ["--pull"]),
        (("--no-cache", "--pull"), ["--no-cache", "--pull"]),
    ],
)
def test_build_options_reach_docker_build(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    flags: tuple[str, ...],
    expected: list[str],
) -> None:
    _project(tmp_path, monkeypatch)
    builds = _Builds(monkeypatch)
    assert _invoke("image", "-q", *flags)[0] == 0
    (command,) = builds.commands
    assert command[:2] == ["docker", "build"]
    assert command[2 : 2 + len(expected)] == expected
    assert command[2 + len(expected) :] == ["--file", "Dockerfile", "--tag=t", "."]


def test_a_failed_image_build_exits_1(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _project(tmp_path, monkeypatch)
    _Builds(monkeypatch, fail=True)
    code, out, err = _invoke("image", "-q")
    assert code == 1
    assert out == ""  # no tag for an image that does not exist
    assert "Docker image build failed (my-paper-builder)" in err


def test_dockerfile_is_printed_and_nothing_is_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, monkeypatch)
    builds = _Builds(monkeypatch)
    code, out, _ = _invoke("image", "--dockerfile")
    assert code == 0
    assert builds.commands == []
    assert out.startswith("FROM ubuntu:26.04")
    assert "Install paperkit CLI" in out and "WORKDIR /paper" in out
    assert out == docker.render_dockerfile(load_config(tmp_path / ".paperkit.toml"))


def test_the_dockerfile_follows_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, monkeypatch, TYPST)
    typst = _invoke("image", "--dockerfile")[1]
    assert "typst --version" in typst and "texlive" not in typst

    (tmp_path / "requirements.txt").write_text("numpy==2.5.5\n")
    (tmp_path / ".paperkit.toml").write_text(
        LATEX + '\n[plots]\npython = "3.14.4"\nrequirements = "requirements.txt"\n'
    )
    with_plots = _invoke("image", "--dockerfile")[1]
    assert plots.IMAGE_VENV in with_plots and "uv --no-cache python install 3.14.4" in with_plots


def test_a_bad_config_is_one_line_not_a_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, monkeypatch, '[build]\nengine = "word"\n')
    code, _, err = _invoke("image", "-q")
    assert code == 1
    assert "engine" in err and "Traceback" not in err


# ----------------------------------------------------------- the build's time


@pytest.fixture
def _no_epoch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(reproducible.EPOCH_VAR, raising=False)


def test_a_resolved_timestamp_travels_to_the_container() -> None:
    for source in ("git", "config", "environment"):
        env = reproducible.container_env(reproducible.SourceDate(1700000000, source))
        assert env == {"SOURCE_DATE_EPOCH": "1700000000"}


def test_a_current_time_fallback_does_not_travel() -> None:
    # Passed along, "now" would look deliberate in the container and the
    # build there would not say that it is not reproducible.
    fallback = reproducible.SourceDate(1700000000, reproducible.CURRENT_TIME, warning="w")
    assert reproducible.container_env(fallback) == {}


@pytest.mark.usefixtures("_no_epoch")
def test_no_timestamp_is_a_warning_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A job running inside the image: no git, no SOURCE_DATE_EPOCH, and the
    # default setting, "git".
    monkeypatch.setattr(reproducible, "git_epoch", lambda root: None)
    (tmp_path / ".paperkit.toml").write_text('[project]\nmain = "paper"\n')
    config = load_config(tmp_path / ".paperkit.toml")
    row = check_source_date(config)
    assert row is not None
    assert (row.name, row.status) == ("Source date", CheckStatus.WARNING)
    assert "not byte-reproducible" in row.messages[0]
    assert any("SOURCE_DATE_EPOCH" in m for m in row.messages)

    # It is one of the build's rows, so --strict fails on it.
    config.checks.font_embedding = False
    results = run_all_checks(config, BuildResult(output_dir=tmp_path, success=True))
    assert "Source date" in [r.name for r in results]

    from paperkit.report import exit_code

    assert exit_code([row]) == 0
    assert exit_code([row], strict=True) == 1


@pytest.mark.usefixtures("_no_epoch")
def test_a_pinned_build_has_no_such_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reproducible, "git_epoch", lambda root: None)
    (tmp_path / ".paperkit.toml").write_text('[build]\nsource_date_epoch = "2026-12-08"\n')
    assert check_source_date(load_config(tmp_path / ".paperkit.toml")) is None

    (tmp_path / ".paperkit.toml").write_text('[project]\nmain = "paper"\n')
    config = load_config(tmp_path / ".paperkit.toml")
    monkeypatch.setenv(reproducible.EPOCH_VAR, "1700000000")  # what the CI job exports
    assert check_source_date(config) is None
    monkeypatch.delenv(reproducible.EPOCH_VAR)
    monkeypatch.setattr(reproducible, "git_epoch", lambda root: 1700000000)
    assert check_source_date(config) is None


def test_the_test_double_prints_where_pythainer_does(capsys: pytest.CaptureFixture[str]) -> None:
    # Guard for the tests above: the redirection sends stdout to stderr.
    with docker._stdout_to_stderr():
        print("progress")
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", "progress\n")
    assert sys.stdout is not sys.stderr
