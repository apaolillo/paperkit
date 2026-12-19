# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""Tests for the check on floats the text never refers to."""

import json
from pathlib import Path

import pytest

from paperkit import floats
from paperkit.builder import BuildResult
from paperkit.checks import CheckStatus, run_all_checks
from paperkit.config import PaperkitConfig, load_config, parse_unreferenced_floats

# -- .aux lines, as the classes write them --------------------------------------------


def _lof(ext: str, kind: str, number: str, page: int, anchor: str | None = None) -> str:
    """The list entry a \\caption writes; *anchor* is what hyperref appends."""
    tail = f"{{{anchor}}}" if anchor is not None else ""
    return (
        f"\\@writefile{{{ext}}}{{\\contentsline {{{kind}}}"
        f"{{\\numberline {{{number}}}{{\\ignorespaces A \\texttt  {{caption}}}}}}{{{page}}}{tail}}}"
    )


def _label(key: str, number: str, page: int, anchor: str | None = None) -> str:
    if anchor is None:
        return f"\\newlabel{{{key}}}{{{{{number}}}{{{page}}}}}"
    return f"\\newlabel{{{key}}}{{{{{number}}}{{{page}}}{{A caption}}{{{anchor}}}{{}}}}"


def _section(number: str, page: int) -> str:
    return (
        f"\\@writefile{{toc}}{{\\contentsline {{section}}{{\\numberline {{{number}}}Title}}"
        f"{{{page}}}{{section.{number}}}}}"
    )


def _aux(tmp_path: Path, lines: list[str], name: str = "paper.aux") -> Path:
    path = tmp_path / name
    path.write_text("\\relax\n" + "\n".join(lines) + "\n")
    return path


def _summary(found: list[floats.Float]) -> list[tuple[str, list[str], list[str]]]:
    return [(f.title, f.labels, f.sub_labels) for f in found]


# -- the floats of a build ------------------------------------------------------------


def test_floats_and_their_labels_with_hyperref(tmp_path: Path) -> None:
    aux = _aux(
        tmp_path,
        [
            _section("1", 1),
            _label("sec:intro", "1", 1, "section.1"),
            _lof("lof", "figure", "1", 2, "figure.1"),
            _label("fig:a", "1", 2, "figure.1"),
            _lof("lot", "table", "1", 3, "table.1"),
            _label("tab:a", "1", 3, "table.1"),
        ],
    )
    assert _summary(floats.parse_aux_floats(aux)) == [
        ("Figure 1 (page 2)", ["fig:a"], []),
        ("Table 1 (page 3)", ["tab:a"], []),
    ]


def test_floats_without_hyperref(tmp_path: Path) -> None:
    """Two-field labels carry no anchor: the order of the lines decides."""
    aux = _aux(
        tmp_path,
        [
            _lof("lof", "figure", "1", 2),
            _label("fig:a", "1", 2),
            _lof("lot", "table", "1", 2),
            _label("tab:a", "1", 2),
        ],
    )
    assert _summary(floats.parse_aux_floats(aux)) == [
        ("Figure 1 (page 2)", ["fig:a"], []),
        ("Table 1 (page 2)", ["tab:a"], []),
    ]


def test_an_anchor_of_another_float_kind_does_not_mislead(tmp_path: Path) -> None:
    """A listing captioned inside a figure float gets a `figure` anchor."""
    aux = _aux(
        tmp_path,
        [
            _lof("lol", "listing", "4", 8, "figure.caption.10"),
            _label("code:a", "4", 8, "figure.caption.10"),
            _lof("lof", "figure", "2", 8, "figure.caption.10"),
            _label("fig:a", "2", 8, "figure.caption.10"),
        ],
    )
    assert _summary(floats.parse_aux_floats(aux)) == [
        ("Listing 4 (page 8)", ["code:a"], []),
        ("Figure 2 (page 8)", ["fig:a"], []),
    ]


def test_an_equation_with_the_same_number_is_not_the_label(tmp_path: Path) -> None:
    aux = _aux(
        tmp_path,
        [
            _lof("lof", "figure", "1", 2, "figure.1"),
            _label("eq:one", "1", 2, "equation.1"),
        ],
    )
    assert _summary(floats.parse_aux_floats(aux)) == [("Figure 1 (page 2)", [], [])]


def test_a_label_before_its_caption_names_the_section(tmp_path: Path) -> None:
    aux = _aux(
        tmp_path,
        [
            _section("3", 4),
            _label("fig:early", "3", 4, "section.3"),
            _lof("lof", "figure", "2", 4, "figure.2"),
        ],
    )
    assert _summary(floats.parse_aux_floats(aux)) == [("Figure 2 (page 4)", [], [])]


def test_sub_floats_belong_to_their_parent(tmp_path: Path) -> None:
    aux = _aux(
        tmp_path,
        [
            _lof("lof", "figure", "6", 3, "figure.6"),
            _label("fig:other", "6", 3, "figure.6"),
            _label("lst:c", "6c", 9, "listing.caption.12"),
            _label("sub@lst:c", "c", 9, "listing.caption.12"),
            _lof("lol", "listing", "6", 9, "listing.caption.12"),
            _label("lst:all", "6", 9, "listing.caption.12"),
            _lof("lof", "subfigure", "(a)", 9, "subfigure.6.1"),
        ],
    )
    assert _summary(floats.parse_aux_floats(aux)) == [
        ("Figure 6 (page 3)", ["fig:other"], []),
        ("Listing 6 (page 9)", ["lst:all"], ["lst:c"]),
    ]


def test_appendix_numbers_lstlisting_and_included_aux(tmp_path: Path) -> None:
    _aux(
        tmp_path,
        [
            _lof("lof", "figure", "A.1", 12, "figure.A.1"),
            _label("fig:app", "A.1", 12, "figure.A.1"),
        ],
        name="appendix.aux",
    )
    aux = _aux(
        tmp_path,
        [
            "\\@writefile{lol}{\\contentsline {lstlisting}{\\numberline {1}Code}{2}{lstlisting.1}}",
            _label("lst:prog", "1", 2, "lstlisting.1"),
            "\\@writefile{lol}{\\contentsline {lstlisting}{code/unnumbered.c}{2}{lstlisting.-1}}",
            "\\@writefile{lof}{\\addvspace {10\\p@ }}",
            _lof("loa", "algocf", "1", 3, "algocf.1"),
            "\\@input{appendix.aux}",
        ],
    )
    assert _summary(floats.parse_aux_floats(aux)) == [
        ("Listing 1 (page 2)", ["lst:prog"], []),
        ("Algorithm 1 (page 3)", [], []),
        ("Figure A.1 (page 12)", ["fig:app"], []),
    ]


# -- references in the sources --------------------------------------------------------


def test_any_command_taking_the_key_is_a_reference() -> None:
    keys = {"fig:a", "fig:b", "fig:c", "fig:d", "fig:e", "fig:ab"}
    text = (
        "\\label{fig:a}\\label{fig:b} \\label{fig:c}\\label{fig:d}\\label{fig:e}\\label{fig:ab}\n"
        "See Figure~\\ref{fig:a}, \\cref{fig:b, fig:c} and \\hyperref[fig:d]{here};"
        " \\figref{fig:ab}."
    )
    assert floats.referenced_keys(text, keys) == {"fig:a", "fig:b", "fig:c", "fig:d", "fig:ab"}


def test_a_key_in_the_prose_or_in_its_own_label_is_no_reference() -> None:
    text = "\\label{fig:a} the file fig:a.pdf, and \\includegraphics{fig:a.pdf}"
    assert floats.referenced_keys(text, {"fig:a"}) == set()
    assert floats.referenced_keys(text, set()) == set()


@pytest.mark.parametrize(
    "text",
    [
        "Figures~\\ref{fig:a} to~\\ref{fig:d} show it",
        "Figures \\ref{fig:a}--\\ref{fig:d}",
        "\\ref{fig:a}\\,--\\,\\ref{fig:d}",
        "Figures~\\ref{fig:a} through \\ref{fig:d}",
        "\\crefrange{fig:a}{fig:d}",
        "\\Crefrange*{fig:a}{fig:d}",
    ],
)
def test_a_range_names_its_two_ends(text: str) -> None:
    keys = {"fig:a", "fig:b", "fig:d"}
    assert floats.referenced_ranges(text, keys) == [("fig:a", "fig:d")]


def test_two_references_side_by_side_are_no_range() -> None:
    text = "\\ref{fig:a} and~\\ref{fig:d}, \\ref{fig:a}, \\ref{fig:d}"
    assert floats.referenced_ranges(text, {"fig:a", "fig:d"}) == []


# -- the check on a project -----------------------------------------------------------


def _project(tmp_path: Path, body: str, aux_lines: list[str], toml: str = "") -> PaperkitConfig:
    (tmp_path / ".paperkit.toml").write_text(
        '[project]\nmain = "paper"\ncontent_dirs = ["content", "extra"]\n' + toml
    )
    (tmp_path / "content").mkdir(exist_ok=True)
    (tmp_path / "paper.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n\\input{content/body}\n\\end{document}\n"
    )
    (tmp_path / "content" / "body.tex").write_text(body)
    out = tmp_path / "out" / "paper"
    out.mkdir(parents=True, exist_ok=True)
    _aux(out, aux_lines)
    return load_config(tmp_path / ".paperkit.toml")


def _check(cfg: PaperkitConfig) -> floats.CheckResult:
    return floats.check_floats(cfg, "paper", cfg.root / "out" / "paper" / "paper.aux", None)


_THREE = [
    _lof("lof", "figure", "1", 1, "figure.1"),
    _label("fig:a", "1", 1, "figure.1"),
    _lof("lof", "figure", "2", 2, "figure.2"),
    _label("fig:b", "2", 2, "figure.2"),
    _lof("lot", "table", "1", 3, "table.1"),
]
_THREE_BODY = "\\label{fig:a}\n\\label{fig:b}\nFigure~\\ref{fig:a} shows it.\n"


def test_unreferenced_and_unlabelled_floats_are_a_warning(tmp_path: Path) -> None:
    result = _check(_project(tmp_path, _THREE_BODY, _THREE))
    assert result.name == "Floats"
    assert result.status == CheckStatus.WARNING
    assert result.messages == [
        "Figure 2 (page 2) is never referenced: fig:b",
        "Table 1 (page 3) has no label (put a \\label after its \\caption)",
    ]


def test_a_commented_reference_does_not_count(tmp_path: Path) -> None:
    body = "\\label{fig:a}\n\\label{fig:b}\nText. % Figure~\\ref{fig:a}, \\ref{fig:b}\n"
    result = _check(_project(tmp_path, body, _THREE[:4]))
    assert [m.split(":")[0] for m in result.messages] == [
        "Figure 1 (page 1) is never referenced",
        "Figure 2 (page 2) is never referenced",
    ]


def test_all_referenced_is_clean(tmp_path: Path) -> None:
    body = _THREE_BODY + "And \\cref{fig:b}.\n"
    result = _check(_project(tmp_path, body, _THREE[:4]))
    assert result.status == CheckStatus.CLEAN
    assert result.messages == ["2 float(s), all referenced"]
    assert _check(_project(tmp_path, "Text.\n", [])).messages == ["No floats"]


def test_ignore_and_unlabelled_narrow_the_check(tmp_path: Path) -> None:
    toml = '[checks.unreferenced_floats]\nignore = ["fig:b"]\nunlabelled = false\n'
    assert _check(_project(tmp_path, _THREE_BODY, _THREE, toml)).status == CheckStatus.CLEAN


def test_a_range_covers_the_floats_inside_it(tmp_path: Path) -> None:
    lines = [
        line
        for n in range(1, 6)
        for line in (
            _lof("lof", "figure", str(n), n, f"figure.{n}"),
            _label(f"fig:{n}", str(n), n, f"figure.{n}"),
        )
    ]
    lines.insert(4, _lof("lot", "table", "1", 2, "table.1"))
    lines.insert(5, _label("tab:in", "1", 2, "table.1"))
    labels = "".join(f"\\label{{fig:{n}}}" for n in range(1, 6)) + "\\label{tab:in}\n"
    body = labels + "Figures~\\ref{fig:1} to~\\ref{fig:4} show it.\n"
    result = _check(_project(tmp_path, body, lines))
    # The table inside the range is not a figure, and figure 5 is past its end.
    assert result.messages == [
        "Table 1 (page 2) is never referenced: tab:in",
        "Figure 5 (page 5) is never referenced: fig:5",
    ]


def test_a_reference_to_a_part_reaches_the_whole(tmp_path: Path) -> None:
    lines = [
        _label("fig:left", "1a", 1, "subfigure.1.1"),
        _label("fig:right", "1b", 1, "subfigure.1.2"),
        _lof("lof", "figure", "1", 1, "figure.1"),
        _label("fig:both", "1", 1, "figure.1"),
    ]
    labels = "\\label{fig:left}\\label{fig:right}\\label{fig:both}\n"
    assert _check(_project(tmp_path, labels + "\\ref{fig:right}\n", lines)).status == (
        CheckStatus.CLEAN
    )
    result = _check(_project(tmp_path, labels, lines))
    assert result.messages == ["Figure 1 (page 1) is never referenced: fig:both"]


def test_sources_the_main_file_does_not_input_are_searched_too(tmp_path: Path) -> None:
    """An input that cannot be followed must not turn every float into a finding."""
    cfg = _project(tmp_path, "\\subfile{extra/figs}\nFigure~\\ref{fig:a}.\n", _THREE[:4])
    (tmp_path / "extra").mkdir()
    (tmp_path / "extra" / "figs.tex").write_text("\\label{fig:a}\n\\label{fig:b}\n")
    assert _check(cfg).messages == ["Figure 2 (page 2) is never referenced: fig:b"]


def test_a_label_built_by_a_macro_is_not_judged(tmp_path: Path) -> None:
    body = "\\newcommand{\\fig}[1]{\\label{fig:#1}}\n\\fig{a}\\fig{b}\n"
    result = _check(_project(tmp_path, body, _THREE[:4]))
    assert result.status == CheckStatus.CLEAN
    assert result.show_details
    assert result.messages == [
        "2 float(s), all referenced",
        "Figure 1 (page 1) not checked, its label is built by a macro: fig:a",
        "Figure 2 (page 2) not checked, its label is built by a macro: fig:b",
    ]


def test_no_aux_is_skipped(tmp_path: Path) -> None:
    cfg = _project(tmp_path, "Text.\n", [])
    result = floats.check_floats(cfg, "paper", tmp_path / "missing.aux", None)
    assert result.status == CheckStatus.SKIPPED


def test_the_row_is_part_of_the_report_unless_switched_off(tmp_path: Path) -> None:
    cfg = _project(tmp_path, _THREE_BODY, _THREE)
    out = tmp_path / "out" / "paper"
    build = BuildResult(main="paper", aux=out / "paper.aux", output_dir=out)
    rows = {r.name: r for r in run_all_checks(cfg, build)}
    assert rows["Floats"].status == CheckStatus.WARNING
    cfg.checks.unreferenced_floats.enabled = False
    assert "Floats" not in {r.name for r in run_all_checks(cfg, build)}


# -- Typst ----------------------------------------------------------------------------


def _typst_project(tmp_path: Path, record: dict[str, object]) -> tuple[PaperkitConfig, Path]:
    (tmp_path / ".paperkit.toml").write_text(
        '[project]\nmain = "paper"\n[build]\nengine = "typst"\n'
    )
    (tmp_path / "paper.typ").write_text("= Title\n")
    cites = tmp_path / "paper.cites"
    cites.write_text(json.dumps(record))
    return load_config(tmp_path / ".paperkit.toml"), cites


_QUERIED = [
    {
        "func": "figure",
        "caption": {"func": "caption"},
        "kind": "image",
        "supplement": {"func": "text", "text": "Figure"},
        "numbering": "1",
        "label": "<fig:sun>",
    },
    {"func": "figure", "caption": None, "kind": "image", "numbering": "1"},
    {
        "func": "figure",
        "caption": {"func": "caption"},
        "kind": "table",
        "supplement": {"func": "text", "text": "Table"},
        "numbering": "1",
    },
    {
        "func": "figure",
        "caption": {"func": "caption"},
        "kind": "image",
        "supplement": {"func": "sequence", "children": [{"func": "text", "text": "Fig."}]},
        "numbering": "1",
        "label": "<fig:moon>",
    },
    {"func": "figure", "caption": {"func": "caption"}, "kind": "image", "numbering": None},
]


def test_typst_figures_keeps_the_numbered_captioned_ones() -> None:
    assert floats.typst_figures(_QUERIED) == [
        {"kind": "image", "name": "Figure", "number": "1", "label": "fig:sun"},
        {"kind": "table", "name": "Table", "number": "1", "label": ""},
        {"kind": "image", "name": "Fig.", "number": "2", "label": "fig:moon"},
    ]


def test_typst_check_reads_the_build_record(tmp_path: Path) -> None:
    record = {
        "citations": ["knuth84", "fig:sun"],
        "cite_all": False,
        "figures": floats.typst_figures(_QUERIED),
    }
    cfg, cites = _typst_project(tmp_path, record)
    result = floats.check_floats(cfg, "paper", None, cites)
    assert result.status == CheckStatus.WARNING
    assert result.messages == ["Table 1 has no label", "Fig. 2 is never referenced: fig:moon"]


def test_typst_record_of_an_earlier_version_is_not_judged(tmp_path: Path) -> None:
    cfg, cites = _typst_project(tmp_path, {"citations": [], "cite_all": False})
    result = floats.check_floats(cfg, "paper", None, cites)
    assert result.status == CheckStatus.CLEAN
    assert result.messages == ["not checked: build again to record the figures"]
    assert floats.check_floats(cfg, "paper", None, None).status == CheckStatus.SKIPPED


# -- configuration --------------------------------------------------------------------


def test_config_accepts_a_bool_or_a_table() -> None:
    assert parse_unreferenced_floats(True).enabled is True
    assert parse_unreferenced_floats(False).enabled is False
    cfg = parse_unreferenced_floats({"ignore": ["fig:a"], "unlabelled": False})
    assert (cfg.enabled, cfg.ignore, cfg.unlabelled) == (True, ["fig:a"], False)


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("yes", "expected true, false or a table"),
        ({"ignored": []}, "unknown key(s): ignored"),
        ({"unlabelled": "no"}, "unlabelled: expected true or false"),
    ],
)
def test_config_rejects_what_it_does_not_know(raw: object, message: str) -> None:
    with pytest.raises(ValueError, match=message.replace("(", r"\(").replace(")", r"\)")):
        parse_unreferenced_floats(raw)
