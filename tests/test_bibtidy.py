# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""Tests for the bibtidy command, its sort setting, and trusting the tool's answer."""

import os
from pathlib import Path

import pytest
from click.testing import CliRunner

from paperkit import bibtidy, checks, cli
from paperkit.cli import main
from paperkit.config import PaperkitConfig, load_config
from paperkit.profiles import BaseProfile, get_profile


def test_sort_defaults_to_true() -> None:
    assert PaperkitConfig().checks.bibtex_tidy.sort is True


def test_sorted_args_contain_the_reordering_flags() -> None:
    args = BaseProfile().bibtex_tidy_args()
    assert set(BaseProfile.SORT_ARGS) <= set(args)


def test_unsorted_args_drop_only_the_reordering_flags() -> None:
    profile = BaseProfile()
    sorted_args = profile.bibtex_tidy_args(sort=True)
    unsorted = profile.bibtex_tidy_args(sort=False)
    assert set(sorted_args) - set(unsorted) == set(BaseProfile.SORT_ARGS)
    assert "--curly" in unsorted


def test_config_reads_sort(tmp_path: Path) -> None:
    cfg_path = tmp_path / ".paperkit.toml"
    cfg_path.write_text(
        '[project]\nmain = "p"\n\n[checks]\nbibtex_tidy = { enabled = true, sort = false }\n',
    )
    cfg = load_config(cfg_path)
    assert cfg.checks.bibtex_tidy.sort is False
    args = get_profile(cfg.profile_name).bibtex_tidy_args(sort=cfg.checks.bibtex_tidy.sort)
    assert set(args).isdisjoint(BaseProfile.SORT_ARGS)


def test_config_rejects_non_boolean_sort(tmp_path: Path) -> None:
    cfg_path = tmp_path / ".paperkit.toml"
    cfg_path.write_text('[project]\nmain = "p"\n\n[checks]\nbibtex_tidy = { sort = "yes" }\n')
    with pytest.raises(ValueError, match="true or false"):
        load_config(cfg_path)


def _run(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> tuple[object, list[bool]]:
    """Run the CLI with the host tidy stubbed; returns (result, recorded sort values)."""
    seen: list[bool] = []
    monkeypatch.setattr(cli, "_get_config", lambda ctx: PaperkitConfig())
    monkeypatch.setattr(
        cli,
        "_tidy_host",
        lambda config, force=False: seen.append(config.checks.bibtex_tidy.sort),
    )
    return CliRunner().invoke(cli.main, argv), seen


def test_bibtidy_sorts_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    result, seen = _run(monkeypatch, ["bibtidy", "--no-docker"])
    assert result.exit_code == 0
    assert seen == [True]


def test_bibtidy_no_sort_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    result, seen = _run(monkeypatch, ["bibtidy", "--no-docker", "--no-sort"])
    assert result.exit_code == 0
    assert seen == [False]


def test_tidy_is_a_deprecated_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    result, seen = _run(monkeypatch, ["tidy", "--no-docker", "--no-sort"])
    assert result.exit_code == 0
    assert seen == [False]
    assert "now 'paperkit bibtidy'" in result.output


def test_tidy_alias_is_hidden_from_help() -> None:
    output = CliRunner().invoke(cli.main, ["--help"]).output
    assert "bibtidy" in output
    assert "\n  tidy" not in output


def test_docker_invocation_passes_the_sort_choice(monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[str] = []
    monkeypatch.setattr(cli, "_get_config", lambda ctx: PaperkitConfig())
    import paperkit.docker as docker_mod

    monkeypatch.setattr(docker_mod, "build_image", lambda config, verbose=False: "img")
    monkeypatch.setattr(
        docker_mod,
        "run_in_docker",
        lambda config, command, verbose=False: commands.append(command) or 0,
    )
    assert CliRunner().invoke(cli.main, ["bibtidy", "--no-sort"]).exit_code == 0
    assert commands == ["paperkit bibtidy --no-docker --no-sort"]
    assert CliRunner().invoke(cli.main, ["bibtidy"]).exit_code == 0
    assert commands[-1] == "paperkit bibtidy --no-docker --sort"


# ------------------------------------------------- a tool that can do nothing

# bibtex-tidy before 1.16.0, in what matters here: it works only when its
# standard input is a terminal. Otherwise: exit 0, no output, file untouched.
OLD_TOOL = """#!/bin/sh
[ "$1" = "--version" ] && { echo v1.14.0; exit 0; }
[ -t 0 ] || exit 0
for file; do :; done
echo "Tidying..."
sed -i 's/"Hello"/{Hello}/' "$file"
echo "Done. Successfully tidied 1 entries."
"""
# One that does nothing wherever it runs, as the old tool does where no
# terminal can be made for it.
MUTE_TOOL = '#!/bin/sh\n[ "$1" = "--version" ] && echo v1.14.0\nexit 0\n'

UNTIDY = '@misc{a,\n  title = "Hello",\n}\n'
TIDY = "@misc{a,\n  title = {Hello},\n}\n"


def _tool_project(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    tool: str,
    bib: str,
    bibtex: str | None = None,
) -> PaperkitConfig:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "bibtex-tidy"
    script.write_text(tool)
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    # No BibTeX unless a test provides one: the suite must give the same
    # answers on a machine with TeX and on one without.
    if bibtex is None:
        monkeypatch.setattr(bibtidy, "_bibtex", lambda: None)
    else:
        fake = bin_dir / "bibtex"
        fake.write_text(bibtex)
        fake.chmod(0o755)
    (tmp_path / "refs.bib").write_text(bib)
    (tmp_path / ".paperkit.toml").write_text('[project]\nmain = "p"\nbib = "refs.bib"\n')
    return load_config(tmp_path / ".paperkit.toml")


def _without_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_pty() -> tuple[int, int]:
        raise OSError("out of pty devices")

    monkeypatch.setattr(bibtidy.os, "openpty", no_pty)
    monkeypatch.setattr("sys.stdin", open(os.devnull))  # noqa: SIM115


def test_the_old_tool_is_given_a_terminal_and_so_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The suite itself runs without a terminal on stdin, which is the
    # situation of a CI job: the answer must not depend on it.
    config = _tool_project(tmp_path, monkeypatch, OLD_TOOL, UNTIDY)
    result = checks.check_bibtex_tidy(config)
    assert result.status == checks.CheckStatus.WARNING
    assert "refs.bib is not tidy" in result.messages[1]
    assert (tmp_path / "refs.bib").read_text() == UNTIDY  # the check never rewrites

    (tmp_path / "refs.bib").write_text(TIDY)
    clean = checks.check_bibtex_tidy(config)
    assert clean.status == checks.CheckStatus.CLEAN
    assert "refs.bib is tidy" in clean.messages[1]


def test_a_tool_that_did_nothing_is_skipped_not_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Unchanged after a silent exit 0 used to read as "tidy".
    config = _tool_project(tmp_path, monkeypatch, MUTE_TOOL, UNTIDY)
    result = checks.check_bibtex_tidy(config)
    assert result.status == checks.CheckStatus.SKIPPED
    assert "did nothing (exit 0, no output)" in result.messages[-1]
    assert not any("is tidy" in m for m in result.messages)


def test_without_any_terminal_the_old_tool_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _tool_project(tmp_path, monkeypatch, OLD_TOOL, UNTIDY)
    _without_a_terminal(monkeypatch)
    assert checks.check_bibtex_tidy(config).status == checks.CheckStatus.SKIPPED


def test_bibtidy_fails_loudly_when_the_tool_did_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _tool_project(tmp_path, monkeypatch, MUTE_TOOL, UNTIDY)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(main, ["bibtidy", "--no-docker"])
    assert result.exit_code == 1
    assert "did nothing" in result.output and "refs.bib is unchanged" in result.output
    assert "tidied" not in result.output


def test_bibtidy_tidies_through_the_old_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _tool_project(tmp_path, monkeypatch, OLD_TOOL, UNTIDY)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(main, ["bibtidy", "--no-docker"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "refs.bib").read_text() == TIDY


def test_a_run_is_judged_by_what_it_printed() -> None:
    assert bibtidy.TidyRun(0, "", "").did_nothing
    assert bibtidy.TidyRun(0, "\n", "NOTICE: ...").did_nothing  # stderr is not an answer
    assert not bibtidy.TidyRun(0, "Tidying...\nDone.", "").did_nothing
    assert not bibtidy.TidyRun(1, "", "parse error").did_nothing  # a failure is a failure


# What the real tool does with an entry that is never closed.
FAILING_TOOL = """#!/bin/sh
[ "$1" = "--version" ] && { echo v1.14.0; exit 0; }
echo "Tidying..."
echo "    throw new BibTeXSyntaxError(input, node, i, line, column);" >&2
echo "BibTeXSyntaxError [Syntax Error]: Line 5:2: Syntax Error in concat" >&2
echo "Node.js v22" >&2
exit 1
"""


def test_a_file_the_tool_cannot_read_is_not_tidy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The tool leaves a file it cannot parse untouched; unchanged, again.
    config = _tool_project(tmp_path, monkeypatch, FAILING_TOOL, "@misc{a,\n  title = {Unclosed\n")
    result = checks.check_bibtex_tidy(config)
    assert result.status == checks.CheckStatus.WARNING
    assert "bibtex-tidy could not read refs.bib (exit 1)" in result.messages
    assert result.messages[-1].strip().startswith("BibTeXSyntaxError [Syntax Error]: Line 5:2")
    assert not any("is tidy" in m for m in result.messages)


def test_the_error_line_is_picked_from_the_noise() -> None:
    run = bibtidy.TidyRun(1, "", "at file.js:3\nSomeError: bad thing\nNode.js v22\n")
    assert run.error == "SomeError: bad thing"
    assert bibtidy.TidyRun(1, "", "something odd\n").error == "something odd"
    assert bibtidy.TidyRun(3, "", "").error == "exit 3"


DUPLICATE = "DUPLICATE_ENTRY: Duplicate detected. The citation key a has already been used."


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_duplicates_are_read_from_either_stream(stream: str) -> None:
    # stdout up to bibtex-tidy 1.14, stderr since 1.15.
    out = f"Tidying...\n{DUPLICATE}\nDone." if stream == "stdout" else "Tidying...\nDone."
    err = f"NOTICE: ...\n{DUPLICATE}\n" if stream == "stderr" else ""
    run = bibtidy.TidyRun(0, out, err)
    assert run.duplicates == ["Duplicate detected. The citation key a has already been used."]
    assert bibtidy.TidyRun(0, "Tidying...\nDone.", "NOTICE: ...").duplicates == []


def test_the_check_warns_on_duplicates_printed_on_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = (
        '#!/bin/sh\n[ "$1" = "--version" ] && { echo v1.16.0; exit 0; }\n'
        f'echo "Tidying..."\necho "{DUPLICATE}" >&2\necho "Done."\n'
    )
    config = _tool_project(tmp_path, monkeypatch, tool, TIDY)
    result = checks.check_bibtex_tidy(config)
    assert result.status == checks.CheckStatus.WARNING
    assert "citation key a has already been used" in result.messages[-1]


def test_the_pin_has_one_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A bump is one line; the default, the profiles and `paperkit init` follow.
    pin = bibtidy.KNOWN_GOOD_VERSION
    assert PaperkitConfig().checks.bibtex_tidy.version == pin
    assert BaseProfile().bibtex_tidy_version() == pin
    monkeypatch.chdir(tmp_path)
    assert CliRunner().invoke(main, ["init", "--texlive", "distro"]).exit_code == 0
    assert f'version = "{pin}"' in (tmp_path / ".paperkit.toml").read_text()
    assert load_config(tmp_path / ".paperkit.toml").checks.bibtex_tidy.version == pin


# ------------------------------------------------------------ the syntax gate

# Logs BibTeX 0.99d writes, for an entry never closed, for a value whose
# brace is never closed, and for a sound file with a repeated key.
BLG_UNTERMINATED = """This is BibTeX, Version 0.99d (TeX Live 2025/Debian)
The top-level auxiliary file: check.aux
The style file: plain.bst
Database file #1: check.bib
I was expecting a `,' or a `}'---line 5 of file check.bib
 :
 : @misc{intact,
(Error may have been on previous line)
I'm skipping whatever remains of this entry
Warning--empty author in intact
(There was 1 error message)
"""
BLG_SWALLOWED = """Database file #1: check.bib
Illegal end of database file---line 4 of file check.bib
 :   title = {Fine}}
 :
I'm skipping whatever remains of this entry
(There was 1 error message)
"""
BLG_REPEATED = """Database file #1: check.bib
Repeated entry---line 6 of file check.bib
 : @misc{first
 :            ,
I'm skipping whatever remains of this entry
Warning--string name "venue" is undefined
--line 3 of file check.bib
(There was 1 error message)
"""


def _fake_bibtex(blg: str, code: int) -> str:
    """A bibtex that writes *blg* next to the .aux it is given, as the real one does."""
    return f"#!/bin/sh\ncat > \"$1.blg\" <<'BLG'\n{blg}BLG\nexit {code}\n"


def test_syntax_errors_are_read_from_the_log() -> None:
    (error,) = bibtidy.parse_blg_errors(BLG_UNTERMINATED)
    assert (error.line, error.message) == (5, "I was expecting a `,' or a `}'")
    assert str(error) == "line 5: I was expecting a `,' or a `}'"
    (error,) = bibtidy.parse_blg_errors(BLG_SWALLOWED)
    assert (error.line, error.message) == (4, "Illegal end of database file")


def test_a_repeated_key_and_warnings_are_not_syntax_errors() -> None:
    # A formatter can handle both, and reports duplicates itself.
    assert bibtidy.parse_blg_errors(BLG_REPEATED) == []
    assert bibtidy.parse_blg_errors("Warning--empty year in a\n(There was 1 warning)\n") == []


def test_without_bibtex_there_is_no_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A Typst image has no TeX Live. None is "could not ask", not "no error".
    _tool_project(tmp_path, monkeypatch, OLD_TOOL, TIDY)
    assert bibtidy.syntax_errors(tmp_path / "refs.bib") is None


def test_bibtex_is_asked_on_a_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _tool_project(tmp_path, monkeypatch, OLD_TOOL, UNTIDY, bibtex=_fake_bibtex(BLG_SWALLOWED, 2))
    before = sorted(p.name for p in tmp_path.iterdir())
    (error,) = bibtidy.syntax_errors(tmp_path / "refs.bib") or []
    assert error.line == 4
    assert sorted(p.name for p in tmp_path.iterdir()) == before  # no .aux or .blg left here
    assert (tmp_path / "refs.bib").read_text() == UNTIDY


def test_the_check_stops_at_a_syntax_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The formatter is not run on a file BibTeX cannot read: the stand-in
    # would "tidy" it and the check would then talk about formatting.
    config = _tool_project(
        tmp_path, monkeypatch, OLD_TOOL, UNTIDY, bibtex=_fake_bibtex(BLG_UNTERMINATED, 2)
    )
    result = checks.check_bibtex_tidy(config)
    assert result.status == checks.CheckStatus.WARNING
    assert "refs.bib has a syntax error BibTeX stops at; not tidied" in result.messages
    assert result.messages[-1] == "  refs.bib, line 5: I was expecting a `,' or a `}'"
    assert not any("is not tidy" in m or "is tidy" in m for m in result.messages)


def test_a_sound_file_passes_the_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _tool_project(
        tmp_path, monkeypatch, OLD_TOOL, UNTIDY, bibtex=_fake_bibtex(BLG_REPEATED, 2)
    )
    assert bibtidy.syntax_errors(tmp_path / "refs.bib") == []
    assert "refs.bib is not tidy" in checks.check_bibtex_tidy(config).messages[1]


def test_bibtidy_leaves_a_malformed_file_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _tool_project(tmp_path, monkeypatch, OLD_TOOL, UNTIDY, bibtex=_fake_bibtex(BLG_SWALLOWED, 2))
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(main, ["bibtidy", "--no-docker"])
    assert result.exit_code == 1
    assert "refs.bib has a syntax error BibTeX stops at; left untouched" in result.output
    assert "refs.bib, line 4: Illegal end of database file" in result.output
    assert "--force" in result.output
    assert (tmp_path / "refs.bib").read_text() == UNTIDY

    forced = CliRunner().invoke(main, ["bibtidy", "--no-docker", "--force"])
    assert forced.exit_code == 0, forced.output
    assert (tmp_path / "refs.bib").read_text() == TIDY


def test_force_follows_the_command_into_the_container(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from paperkit import docker

    _tool_project(tmp_path, monkeypatch, OLD_TOOL, UNTIDY)
    monkeypatch.chdir(tmp_path)
    commands: list[str] = []
    monkeypatch.setattr(docker, "build_image", lambda *a, **k: "tag")
    monkeypatch.setattr(
        docker, "run_in_docker", lambda config, command, **k: commands.append(command) or 0
    )
    assert CliRunner().invoke(main, ["bibtidy", "--force"]).exit_code == 0
    assert CliRunner().invoke(main, ["bibtidy"]).exit_code == 0
    assert commands == [
        "paperkit bibtidy --no-docker --sort --force",
        "paperkit bibtidy --no-docker --sort",
    ]


# ------------------------------------------------------------ after the fact

BEFORE = (
    '@string{venue = "A Venue"}\n\n'
    "@misc{zeta,\n  booktitle = venue,\n}\n\n"
    "@misc{alpha,\n  note = {In } # venue,\n}\n"
)
# What sorting by key makes of it: the definition travels with zeta.
SORTED = (
    "@misc{alpha,\n  note = {In } # venue,\n}\n\n"
    '@string{venue = "A Venue"}\n\n'
    "@misc{zeta,\n  booktitle = venue,\n}\n"
)
# What a swallowed entry looks like afterwards: its text inside a value.
SWALLOWED = "@misc{zeta,\n  booktitle = {venue @misc{alpha, note = {In }}},\n}\n"


def test_entry_keys_are_counted_and_definitions_are_not_entries() -> None:
    assert bibtidy.entry_keys(BEFORE) == {"zeta": 1, "alpha": 1}
    assert bibtidy.entry_keys("@misc{a,}\n@MISC{a,}\n@comment{x}\n@preamble{y}\n") == {"a": 2}
    assert bibtidy.entry_keys(SWALLOWED) == {"zeta": 1}  # alpha is text now, not an entry


def test_a_string_defined_after_its_use_is_found() -> None:
    assert bibtidy.strings_defined_late(BEFORE) == []
    assert bibtidy.strings_defined_late(SORTED) == [("venue", "alpha")]
    # A word in braces is text, not a use of the macro; nor is a longer name.
    text = '@misc{a,\n  title = {venue},\n  note = venues,\n}\n@string{venue = "V"}\n'
    assert bibtidy.strings_defined_late(text) == []


def test_damage_is_what_changed_in_meaning() -> None:
    assert bibtidy.damage(BEFORE, BEFORE) == []
    assert bibtidy.damage(BEFORE, BEFORE.replace("  booktitle", "  booktitle   ")) == []
    (moved,) = bibtidy.damage(BEFORE, SORTED)
    assert moved.startswith("@string venue would end up after alpha, which uses it")
    (lost,) = bibtidy.damage(BEFORE, SWALLOWED)
    assert lost == "1 entry(ies) would be lost: alpha"
    # Already so before tidying: not something tidying did.
    assert bibtidy.damage(SORTED, SORTED) == []


# A formatter that sorts the two entries of BEFORE, as bibtex-tidy does.
SORTING_TOOL = f"""#!/bin/sh
[ "$1" = "--version" ] && {{ echo v1.14.0; exit 0; }}
for file; do :; done
echo "Tidying..."
cat > "$file" <<'BIB'
{SORTED}BIB
echo "Done."
"""


def test_bibtidy_restores_a_file_that_tidying_would_damage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _tool_project(tmp_path, monkeypatch, SORTING_TOOL, BEFORE)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(main, ["bibtidy", "--no-docker"])
    assert result.exit_code == 1
    assert "Tidying would damage refs.bib; it was restored" in result.output
    assert "@string venue would end up after alpha" in result.output
    assert "--no-sort" in result.output
    assert (tmp_path / "refs.bib").read_text() == BEFORE

    forced = CliRunner().invoke(main, ["bibtidy", "--no-docker", "--force"])
    assert forced.exit_code == 0
    assert (tmp_path / "refs.bib").read_text() == SORTED


def test_the_check_says_when_tidying_would_damage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _tool_project(tmp_path, monkeypatch, SORTING_TOOL, BEFORE)
    result = checks.check_bibtex_tidy(config)
    assert result.status == checks.CheckStatus.WARNING
    assert "refs.bib cannot be tidied safely as it is:" in result.messages
    assert any("@string venue would end up after alpha" in m for m in result.messages)
    assert not any("To fix, run" in m for m in result.messages)  # not advice to follow


def test_the_check_reports_a_string_already_defined_late(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A file tidied before this guard existed: tidy by format, wrong by order.
    config = _tool_project(tmp_path, monkeypatch, SORTING_TOOL, SORTED)
    result = checks.check_bibtex_tidy(config)
    assert result.status == checks.CheckStatus.WARNING
    assert (
        "@string venue is defined after alpha, which uses it: BibTeX leaves that field empty"
        in result.messages
    )
