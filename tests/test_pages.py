# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""Tests for page-limit arithmetic, including acknowledgments as content."""

from pathlib import Path

import pytest

from paperkit import checks, pages
from paperkit.builder import BuildResult
from paperkit.checks import CheckStatus
from paperkit.config import PaperkitConfig, load_config

BODY = "body text\n" * 30


def _page(*headings: str) -> str:
    """A page whose headings sit after a running header and body text."""
    out = ["running header"]
    for heading in headings:
        out.append(BODY)
        out.append(heading)
    out.append(BODY)
    return "\n".join(out)


def _top(heading: str) -> str:
    """A page starting with *heading* (only a running header above it)."""
    return f"running header\n{heading}\n{BODY}"


def _ends(pages_text: list[str], ack_counts: bool = False) -> tuple[int | None, int | None]:
    refs = pages.find_heading_pos(pages_text, r"(?i)\b(references|bibliography)\b")
    ack = pages.find_heading_pos(pages_text, r"(?i)acknowledg")
    return pages.content_end_pages(pages_text, refs, ack, ack_counts)


# -- fixtures from the acceptance list ---------------------------------------------


def _acks_after_limit() -> list[str]:
    """14 pages of body; p15 starts with the acks, references follow on p15."""
    return [_page() for _ in range(14)] + [_top("Acknowledgments") + "\nReferences\n"]


def _acks_inside_limit() -> list[str]:
    """Body runs to p13; p14 starts with the acks and has the references below."""
    return [_page() for _ in range(13)] + [_top("Acknowledgments") + BODY + "\nReferences\n"]


def _no_acks() -> list[str]:
    """14 pages of body, references at the top of p15."""
    return [_page() for _ in range(14)] + [_top("References")]


def _refs_before_acks() -> list[str]:
    """References at the top of p15, acknowledgments after them."""
    return [_page() for _ in range(14)] + [_top("References") + BODY + "\nAcknowledgments\n"]


def test_acks_after_limit_are_exempt_by_default() -> None:
    # Both sections are the exempt tail: the body ends before the acks.
    assert _ends(_acks_after_limit()) == (14, 14)


def test_acks_after_limit_count_as_content_with_the_flag() -> None:
    # Only the references are exempt, so the acks push the body to p15.
    assert _ends(_acks_after_limit(), ack_counts=True) == (15, 14)


def test_acks_inside_limit_pass_in_both_modes() -> None:
    assert _ends(_acks_inside_limit()) == (13, 13)
    assert _ends(_acks_inside_limit(), ack_counts=True) == (14, 13)


def test_without_acknowledgments_both_modes_agree() -> None:
    assert _ends(_no_acks()) == (14, None)
    assert _ends(_no_acks(), ack_counts=True) == (14, None)


def test_references_before_acknowledgments() -> None:
    # The body ends at the references either way; only before_ack differs.
    assert _ends(_refs_before_acks()) == (14, 14)
    assert _ends(_refs_before_acks(), ack_counts=True) == (14, 15)


def test_no_sections_at_all() -> None:
    assert _ends([_page() for _ in range(3)]) == (None, None)
    assert _ends([_page() for _ in range(3)], ack_counts=True) == (None, None)


# -- config ------------------------------------------------------------------------


def test_flag_defaults_to_false() -> None:
    assert PaperkitConfig().page_limits.ack_counts_as_content is False


def test_config_reads_the_flag(tmp_path: Path) -> None:
    cfg_path = tmp_path / ".paperkit.toml"
    cfg_path.write_text(
        '[project]\nmain = "p"\n\n[page_limits]\nbefore_refs = 14\nack_counts_as_content = true\n',
    )
    limits = load_config(cfg_path).page_limits
    assert limits.ack_counts_as_content is True
    assert limits.before_refs == 14


def test_config_rejects_non_boolean_flag(tmp_path: Path) -> None:
    cfg_path = tmp_path / ".paperkit.toml"
    cfg_path.write_text(
        '[project]\nmain = "p"\n\n[page_limits]\nack_counts_as_content = "yes"\n',
    )
    with pytest.raises(ValueError, match="true or false"):
        load_config(cfg_path)


# -- report line -------------------------------------------------------------------


def _check(
    monkeypatch: pytest.MonkeyPatch, stats: pages.PageStats, **limits: object
) -> tuple[CheckStatus, str]:
    cfg = PaperkitConfig()
    for key, value in limits.items():
        setattr(cfg.page_limits, key, value)
    monkeypatch.setattr(pages, "gather", lambda **kwargs: stats)
    result = checks.check_pages(cfg, BuildResult(pdf=Path("paper.pdf")))
    return result.status, result.messages[0]


def test_report_flags_the_overage_and_says_acks_are_counted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stats = pages.PageStats(total=16, refs_page=15, ack_page=15, before_refs=15, before_ack=14)
    status, summary = _check(monkeypatch, stats, before_refs=14, ack_counts_as_content=True)
    assert status == CheckStatus.ERROR
    assert "before refs 15/14 (refs start p.15; acks counted)" in summary
    assert "\u274c" in summary


def test_report_unchanged_without_the_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    stats = pages.PageStats(total=16, refs_page=15, ack_page=15, before_refs=14, before_ack=14)
    status, summary = _check(monkeypatch, stats, before_refs=14)
    assert status == CheckStatus.CLEAN
    assert "before refs 14/14 (refs start p.15) \u2714" in summary
    assert "acks counted" not in summary


# -- several targets ---------------------------------------------------------------

_MULTI = """[project]
main = ["paper", "supp", "preprint"]

[page_limits]
before_refs = 12
ack_counts_as_content = true
"""


def _multi(tmp_path: Path, extra: str = "") -> PaperkitConfig:
    for name in ("paper", "supp", "preprint"):
        (tmp_path / f"{name}.tex").write_text("")
    cfg_path = tmp_path / ".paperkit.toml"
    cfg_path.write_text(_MULTI + extra)
    return load_config(cfg_path)


def _check_target(
    monkeypatch: pytest.MonkeyPatch, cfg: PaperkitConfig, main: str, stats: pages.PageStats
) -> tuple[CheckStatus, str]:
    monkeypatch.setattr(pages, "gather", lambda **kwargs: stats)
    result = checks.check_pages(cfg, BuildResult(main=main, pdf=Path(f"{main}.pdf")))
    return result.status, result.messages[0]


def test_the_limit_is_the_first_targets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _multi(tmp_path)
    over = pages.PageStats(total=33, refs_page=33, before_refs=32)

    status, summary = _check_target(monkeypatch, cfg, "paper", over)
    assert status == CheckStatus.ERROR
    assert "before refs 32/12" in summary

    status, summary = _check_target(monkeypatch, cfg, "supp", over)
    assert status == CheckStatus.CLEAN
    assert "total 33" in summary and "before refs 32 (refs start p.33)" in summary
    assert "no limit ([page_limits] applies to paper)" in summary
    assert "\u274c" not in summary and "\u2714" not in summary


def test_a_target_without_limit_keeps_the_detection_settings(tmp_path: Path) -> None:
    limits = _multi(tmp_path).limits_for("supp")
    assert not limits.has_limit
    assert limits.ack_counts_as_content is True


def test_a_target_can_have_its_own_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _multi(tmp_path, "\n[page_limits.targets.supp]\ntotal = 20\n")
    limits = cfg.limits_for("supp")
    # Its own numbers, not the paper's; detection inherited.
    assert (limits.total, limits.before_refs) == (20, None)
    assert limits.ack_counts_as_content is True

    stats = pages.PageStats(total=33, refs_page=33, before_refs=32)
    status, summary = _check_target(monkeypatch, cfg, "supp", stats)
    assert status == CheckStatus.ERROR
    assert "total 33/20" in summary and "no limit" not in summary

    status, summary = _check_target(monkeypatch, cfg, "preprint", stats)
    assert status == CheckStatus.CLEAN and "no limit" in summary


def test_a_target_table_can_override_detection_and_the_first_target(tmp_path: Path) -> None:
    cfg = _multi(
        tmp_path,
        "\n[page_limits.targets.paper]\nbefore_refs = 14\n"
        "\n[page_limits.targets.supp]\nack_counts_as_content = false\n",
    )
    assert cfg.limits_for("paper").before_refs == 14
    assert cfg.limits_for("supp").ack_counts_as_content is False


def test_only_per_target_limits_still_name_the_unlimited_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("paper", "supp"):
        (tmp_path / f"{name}.tex").write_text("")
    cfg_path = tmp_path / ".paperkit.toml"
    cfg_path.write_text(
        '[project]\nmain = ["paper", "supp"]\n\n[page_limits.targets.supp]\ntotal = 20\n'
    )
    cfg = load_config(cfg_path)
    status, summary = _check_target(monkeypatch, cfg, "paper", pages.PageStats(total=9))
    assert status == CheckStatus.CLEAN
    assert summary.endswith("no limit for this target")


def test_no_limits_anywhere_reads_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("paper", "supp"):
        (tmp_path / f"{name}.tex").write_text("")
    cfg_path = tmp_path / ".paperkit.toml"
    cfg_path.write_text('[project]\nmain = ["paper", "supp"]\n')
    cfg = load_config(cfg_path)
    _, summary = _check_target(monkeypatch, cfg, "supp", pages.PageStats(total=9))
    assert summary == "total 9"


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ("\n[page_limits.targets.nope]\ntotal = 3\n", "no such target"),
        ("\n[page_limits.targets.supp]\ntotl = 3\n", "unknown key"),
        ('\n[page_limits.targets.supp]\ntotal = "3"\n', "number of pages"),
        ("\n[page_limits.targets.supp]\ntotal = true\n", "number of pages"),
        ("targets = 3\n", "one table per target"),
    ],
)
def test_bad_target_tables_are_rejected(tmp_path: Path, extra: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _multi(tmp_path, extra)


# -- stages ------------------------------------------------------------------------

_STAGES = """
[page_limits.targets.supp]
total = 20

[page_limits.stages.camera-ready]
before_refs = 14

[page_limits.stages.camera-ready.targets.supp]
before_refs = 5
"""


def test_without_a_stage_the_plain_tables_apply(tmp_path: Path) -> None:
    cfg = _multi(tmp_path, _STAGES)
    assert cfg.stage is None
    assert cfg.limits_for("paper").before_refs == 12
    assert cfg.limits_for("supp").before_refs is None


def test_a_stage_changes_only_what_it_sets(tmp_path: Path) -> None:
    _multi(tmp_path, _STAGES)
    cfg = load_config(tmp_path / ".paperkit.toml", stage="camera-ready")
    assert cfg.stage == "camera-ready"
    paper, supp = cfg.limits_for("paper"), cfg.limits_for("supp")
    assert (paper.before_refs, paper.ack_counts_as_content) == (14, True)
    # The target keeps its own total and gains the stage's key.
    assert (supp.total, supp.before_refs) == (20, 5)
    assert not cfg.limits_for("preprint").has_limit


def test_the_file_selects_a_stage_and_the_option_overrides_it(tmp_path: Path) -> None:
    _multi(tmp_path, _STAGES + "\n[page_limits.stages.submission]\n")
    path = tmp_path / ".paperkit.toml"
    path.write_text(path.read_text().replace("[project]", '[project]\nstage = "camera-ready"'))
    assert load_config(path).limits_for("paper").before_refs == 14
    assert load_config(path, stage="submission").limits_for("paper").before_refs == 12


def test_the_row_names_the_stage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _multi(tmp_path, _STAGES)
    cfg = load_config(tmp_path / ".paperkit.toml", stage="camera-ready")
    stats = pages.PageStats(total=15, refs_page=14, before_refs=13)
    status, summary = _check_target(monkeypatch, cfg, "paper", stats)
    assert status == CheckStatus.CLEAN
    assert summary.startswith("camera-ready: total 15")
    assert "before refs 13/14" in summary


@pytest.mark.parametrize(
    ("extra", "stage", "message"),
    [
        (_STAGES, "camera_ready", "no .page_limits.stages.camera_ready. table"),
        ("", "final", "none defined"),
        ("\n[page_limits.stages.final]\ntotl = 3\n", None, "unknown key"),
        ("\n[page_limits.stages.final]\ntotal = -1\n", None, "number of pages"),
        ("\n[page_limits.stages.final.targets.nope]\ntotal = 3\n", None, "no such target"),
        ("\n[page_limits.stages.final.targets.supp]\nx = 3\n", None, "unknown key"),
    ],
)
def test_bad_stages_are_rejected(
    tmp_path: Path, extra: str, stage: str | None, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        _multi(tmp_path, extra)
        load_config(tmp_path / ".paperkit.toml", stage=stage)


def test_a_non_string_stage_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "p.tex").write_text("")
    path = tmp_path / ".paperkit.toml"
    path.write_text('[project]\nmain = "p"\nstage = 2\n')
    with pytest.raises(ValueError, match="stage: expected a string"):
        load_config(path)
