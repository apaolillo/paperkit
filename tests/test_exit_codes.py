# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""The exit status must agree with the verdict the report printed."""

from pathlib import Path

import pytest

from paperkit.builder import BuildResult
from paperkit.checks import CheckResult, CheckStatus
from paperkit.report import exit_code, print_multi_summary


def _result(status: CheckStatus, advisory: bool = False) -> CheckResult:
    return CheckResult(name="x", status=status, advisory=advisory)


def test_a_clean_report_succeeds() -> None:
    assert exit_code([_result(CheckStatus.CLEAN)]) == 0


def test_no_checks_at_all_succeeds() -> None:
    assert exit_code([]) == 0


@pytest.mark.parametrize("status", [CheckStatus.WARNING, CheckStatus.SKIPPED])
def test_warnings_and_skips_still_succeed(status: CheckStatus) -> None:
    # A paper with overfull boxes is still a paper you can submit, and a
    # missing tool is not the paper's fault.
    assert exit_code([_result(CheckStatus.CLEAN), _result(status)]) == 0


def test_an_error_fails() -> None:
    assert exit_code([_result(CheckStatus.CLEAN), _result(CheckStatus.ERROR)]) == 1


def test_a_missing_pdf_fails_whatever_the_checks_say() -> None:
    assert exit_code([_result(CheckStatus.CLEAN)], built=False) == 1
    assert exit_code([], built=False) == 1


def test_an_advisory_overrun_does_not_fail_the_build() -> None:
    # The page-limit check prints red without claiming the build is broken.
    assert exit_code([_result(CheckStatus.ERROR, advisory=True)]) == 0


@pytest.mark.parametrize("status", [CheckStatus.WARNING, CheckStatus.SKIPPED, CheckStatus.ERROR])
def test_strict_fails_on_anything_that_is_not_clean(status: CheckStatus) -> None:
    assert exit_code([_result(status)], strict=True) == 1


def test_strict_counts_the_page_limit_too() -> None:
    assert exit_code([_result(CheckStatus.ERROR, advisory=True)], strict=True) == 1


def test_strict_still_passes_a_clean_report() -> None:
    assert exit_code([_result(CheckStatus.CLEAN)], strict=True) == 0


@pytest.mark.parametrize("command", ["build", "check"])
def test_the_flag_is_exposed(command: str) -> None:
    from click.testing import CliRunner

    from paperkit import cli

    result = CliRunner().invoke(cli.main, [command, "--help"])
    assert "--strict" in result.output


# -- the verdict of a run over several targets -------------------------------------

_C, _W, _E = CheckStatus.CLEAN, CheckStatus.WARNING, CheckStatus.ERROR
_CLEAN = "project(s) clean"
_WARNINGS = "project(s) built, see warnings"
_ERRORS = "project(s) built, with errors"
_FAILED = "project(s) failed to build"


@pytest.mark.parametrize(
    ("targets", "shared", "sentence", "status"),
    [
        ([_C, _C, _C], [], "All 3 " + _CLEAN, 0),
        ([_C, _W, _C], [], "3 " + _WARNINGS, 0),
        ([_E, _E, _E], [], "3 " + _ERRORS, 1),  # used to read "All 3 ... clean"
        ([_C, _E, _C], [], "3 " + _ERRORS, 1),
        ([_W, _E, _C], [], "3 " + _ERRORS, 1),  # used to read "see warnings"
        ([_C, _C, _C], [_E], "3 " + _ERRORS, 1),  # used to read "see warnings"
        ([_C, _C, _C], [_W], "3 " + _WARNINGS, 0),
        ([_C, _C, _C], [CheckStatus.SKIPPED], "3 " + _WARNINGS, 0),
    ],
)
def test_the_last_line_of_several_targets_agrees_with_the_exit_status(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    targets: list[CheckStatus],
    shared: list[CheckStatus],
    sentence: str,
    status: int,
) -> None:
    built = BuildResult(output_dir=tmp_path, success=True)
    runs = [(f"t{i}", built, [CheckResult(name="LaTeX", status=s)]) for i, s in enumerate(targets)]
    shared_results = [CheckResult(name="Unused bib", status=s) for s in shared]
    print_multi_summary(runs, shared_results)
    verdict = capsys.readouterr().out.rstrip().splitlines()[-1]

    assert sentence in verdict
    kind = next(k for k in (_CLEAN, _WARNINGS, _ERRORS) if sentence.endswith(k))
    assert not [o for o in {_CLEAN, _WARNINGS, _ERRORS, _FAILED} - {kind} if o in verdict]
    if kind != _CLEAN:
        assert "clean" not in verdict
    # The colour says the same thing: red, yellow, green.
    colour = {_ERRORS: "\033[31m", _WARNINGS: "\033[33m", _CLEAN: "\033[32m"}
    assert next(c for k, c in colour.items() if k in verdict) in verdict
    # What the commands exit with, computed from the same results.
    all_results = [cr for _, _, crs in runs for cr in crs] + shared_results
    assert exit_code(all_results) == status
    # The breakdown in parentheses stays.
    assert "pass, " in verdict and " fail" in verdict


def test_a_target_without_a_pdf_is_still_a_failed_build(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    runs = [
        ("a", BuildResult(output_dir=tmp_path, success=False), []),
        ("b", BuildResult(output_dir=tmp_path, success=True), [CheckResult(name="x", status=_E)]),
    ]
    print_multi_summary(runs)
    verdict = capsys.readouterr().out.rstrip().splitlines()[-1]
    assert "1/2 " + _FAILED in verdict
    assert "clean" not in verdict


def test_an_advisory_overrun_does_not_colour_the_verdict(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    over = CheckResult(name="Pages/Limit", status=_E, advisory=True)
    print_multi_summary([("a", BuildResult(output_dir=tmp_path, success=True), [over])])
    assert "All 1 " + _CLEAN in capsys.readouterr().out
