# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""Tests for [plots]: configuration, the environment, and the shadow run.

The scripts here are run by the interpreter running the tests, which stands
in for the declared one: what is under test is paperkit's handling of a run,
not uv, which the fixtures workflow exercises through the image.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner
from pythainer.builders import render_dockerfile_content

from paperkit import docker, plots
from paperkit.checks import CheckStatus, check_plots, project_plot_checks, summarize_plot_run
from paperkit.cli import main
from paperkit.config import PaperkitConfig, load_config

PINS = "numpy==2.5.5\nmatplotlib==3.11.2\n"

# Writes argv[1] from data.txt and the pinned date; a second argument is an
# extra file written next to it.
SCRIPT = """\
import os, sys
from pathlib import Path
here = Path(__file__).resolve().parent
text = (here / "data.txt").read_text() + os.environ["SOURCE_DATE_EPOCH"]
text += os.environ.get("EXTRA", "")
Path(sys.argv[1]).write_text(text)
for extra in sys.argv[2:]:
    Path(extra).write_text("extra")
"""

CONFIG = """\
[project]
main = "paper"
content_dirs = []

[build]
source_date_epoch = 1000000000

[plots]
python = "3.14.4"
requirements = "plots/requirements.txt"

[[plots.entry]]
name = "one"
script = "plots/make.py"
args = ["figures/one.pdf"]
outputs = ["figures/one.pdf"]

[[plots.entry]]
name = "two"
script = "plots/make.py"
args = ["figures/two.pdf"]
outputs = ["figures/two.pdf"]
"""


def _project(tmp_path: Path, config: str = CONFIG) -> PaperkitConfig:
    (tmp_path / "plots").mkdir()
    (tmp_path / "figures").mkdir()
    (tmp_path / "plots" / "make.py").write_text(SCRIPT)
    (tmp_path / "plots" / "data.txt").write_text("data ")
    (tmp_path / "plots" / "requirements.txt").write_text(PINS)
    (tmp_path / "paper.tex").write_text("\\includegraphics{figures/one}\n")
    (tmp_path / ".paperkit.toml").write_text(config)
    return load_config(tmp_path / ".paperkit.toml")


def _run(config: PaperkitConfig, *names: str, check: bool = False) -> plots.PlotRun:
    return plots.run_plots(config, Path(sys.executable), names, check=check)


@pytest.fixture(autouse=True)
def _no_ambient_epoch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    monkeypatch.delenv(plots.VENV_VAR, raising=False)


# --------------------------------------------------------------- configuration


def test_a_project_without_plots_has_none(tmp_path: Path) -> None:
    (tmp_path / ".paperkit.toml").write_text('[project]\nmain = "paper"\n')
    config = load_config(tmp_path / ".paperkit.toml")
    assert config.plots is None
    assert config.checks.plots is False
    assert project_plot_checks(config) == []


def test_the_plots_table_is_parsed(tmp_path: Path) -> None:
    pc = _project(tmp_path).plots
    assert pc is not None
    assert (pc.python, pc.requirements, pc.uv) == (
        "3.14.4",
        "plots/requirements.txt",
        plots.KNOWN_GOOD_UV,
    )
    assert [e.name for e in pc.entries] == ["one", "two"]
    assert pc.entries[0].args == ["figures/one.pdf"]


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ({"requirements": "r.txt"}, "python: expected an exact version"),
        ({"python": "3.14", "requirements": "r.txt"}, "python: expected an exact version"),
        ({"python": ">=3.13", "requirements": "r.txt"}, "python: expected an exact version"),
        ({"python": "3.14.4"}, "requirements: expected a non-empty path"),
        ({"python": "3.14.4", "requirements": "/etc/r.txt"}, "must be relative"),
        ({"python": "3.14.4", "requirements": "../r.txt"}, "must be relative"),
        ({"python": "3.14.4", "requirements": "r.txt", "pyhton": "x"}, "unknown key(s): pyhton"),
        ({"python": "3.14.4", "requirements": "r.txt", "uv": "latest"}, "uv: expected"),
        ({"python": "3.14.4", "requirements": "r.txt", "uv_sha256": "abc"}, "uv_sha256"),
    ],
)
def test_bad_plots_tables_are_rejected(table: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match="plots") as error:
        plots.parse_plots(table)
    assert message in str(error.value)


def _entry(**changes: object) -> dict[str, object]:
    entry: dict[str, object] = {"name": "a", "script": "s.py", "outputs": ["a.pdf"]}
    entry.update(changes)
    return {"python": "3.14.4", "requirements": "r.txt", "entry": [entry]}


@pytest.mark.parametrize(
    ("table", "message"),
    [
        (_entry(name="has space"), "name: expected letters"),
        (_entry(script="/abs/s.py"), "must be relative"),
        (_entry(outputs=[]), "name at least one file"),
        (_entry(outputs=["../a.pdf"]), "must be relative"),
        (_entry(args="--flag"), "args: expected a list of strings"),
        (_entry(env={"A": 1}), "env: expected a table of strings"),
        (_entry(output="a.pdf"), "unknown key(s): output"),
    ],
)
def test_bad_entries_are_rejected(table: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match="plots.entry") as error:
        plots.parse_plots(table)
    assert message in str(error.value)


def test_two_entries_cannot_share_a_name_or_an_output() -> None:
    table = _entry()
    table["entry"] = [*table["entry"], {"name": "a", "script": "s.py", "outputs": ["b.pdf"]}]  # type: ignore[misc]
    with pytest.raises(ValueError, match="used twice"):
        plots.parse_plots(table)
    table["entry"] = [
        {"name": "a", "script": "s.py", "outputs": ["a.pdf"]},
        {"name": "b", "script": "s.py", "outputs": ["a.pdf"]},
    ]
    with pytest.raises(ValueError, match="an output of both 'a' and 'b'"):
        plots.parse_plots(table)


def test_a_bad_platform_is_rejected(tmp_path: Path) -> None:
    (tmp_path / ".paperkit.toml").write_text('[docker]\nplatform = "windows/amd64"\n')
    with pytest.raises(ValueError, match="platform: expected one of linux/amd64, linux/arm64"):
        load_config(tmp_path / ".paperkit.toml")


# ------------------------------------------------------------------------ pins


def _pins(tmp_path: Path, text: str) -> plots.Pins:
    path = tmp_path / "requirements.txt"
    path.write_text(text)
    return plots.read_pins(path)


def test_exact_pins_are_read_with_comments_and_markers(tmp_path: Path) -> None:
    pins = _pins(
        tmp_path,
        "# the environment\n\nmatplotlib==3.11.2  # the one that matters\n"
        'numpy == 2.5.5\ntzdata==2026.6 ; sys_platform == "win32"\n',
    )
    assert pins == plots.Pins(["matplotlib", "numpy", "tzdata"], hashed=False)


def test_hashes_on_every_pin_turn_on_hash_checking(tmp_path: Path) -> None:
    digest = "a" * 64
    pins = _pins(
        tmp_path,
        f"numpy==2.5.5 \\\n    --hash=sha256:{digest} \\\n    --hash=sha256:{digest}\n"
        f"cycler==0.12.1 --hash=sha256:{digest}\n",
    )
    assert pins == plots.Pins(["numpy", "cycler"], hashed=True)


@pytest.mark.parametrize(
    "line",
    [
        "matplotlib>=3.11",
        "matplotlib",
        "matplotlib~=3.11.2",
        "-r other.txt",
        "-e .",
        "git+https://example.org/repo.git",
        "--index-url https://example.org/simple",
    ],
)
def test_anything_but_an_exact_pin_is_refused(tmp_path: Path, line: str) -> None:
    with pytest.raises(plots.PlotsError, match="is not an exact pin"):
        _pins(tmp_path, f"numpy==2.5.5\n{line}\n")


def test_partial_hashes_and_empty_files_are_refused(tmp_path: Path) -> None:
    with pytest.raises(plots.PlotsError, match="some pins carry hashes and some do not \\(b\\)"):
        _pins(tmp_path, f"a==1 --hash=sha256:{'0' * 64}\nb==2\n")
    with pytest.raises(plots.PlotsError, match="no package is pinned"):
        _pins(tmp_path, "# nothing\n")
    with pytest.raises(plots.PlotsError, match="not found"):
        plots.read_pins(tmp_path / "absent.txt")


def test_the_environment_key_follows_interpreter_and_requirements(tmp_path: Path) -> None:
    config = _project(tmp_path)
    pc = config.plots
    assert pc is not None
    first = plots.env_key(pc, tmp_path)
    assert plots.env_key(pc, tmp_path) == first
    (tmp_path / pc.requirements).write_text(PINS + "cycler==0.12.1\n")
    second = plots.env_key(pc, tmp_path)
    pc.python = "3.13.9"
    assert len({first, second, plots.env_key(pc, tmp_path)}) == 3


# ----------------------------------------------------------------- environment


def test_image_commands_pin_uv_python_and_packages(tmp_path: Path) -> None:
    config = _project(tmp_path)
    pc = config.plots
    assert pc is not None
    commands = plots.image_commands(pc, tmp_path, "x86_64")
    joined = "\n".join(commands)
    assert f"/{plots.KNOWN_GOOD_UV}/uv-x86_64-unknown-linux-gnu.tar.gz" in joined
    assert f"{plots.KNOWN_GOOD_UV_SHA256['x86_64']}  /tmp/uv.tar.gz" in joined
    assert "uv --no-cache python install 3.14.4" in joined
    assert "--python-preference only-managed" in joined
    assert f"--no-deps -r {plots.IMAGE_REQUIREMENTS}" in joined
    assert "--require-hashes" not in joined
    assert "pip check" in joined
    stamp = next(c for c in commands if plots.STAMP in c)
    assert plots.env_key(pc, tmp_path) in stamp


def test_an_unknown_uv_version_needs_its_checksum(tmp_path: Path) -> None:
    config = _project(tmp_path)
    pc = config.plots
    assert pc is not None
    pc.uv = "0.99.0"
    with pytest.raises(ValueError, match="no known checksum for uv 0.99.0 on aarch64"):
        plots.image_commands(pc, tmp_path, "aarch64")
    pc.uv_sha256 = "b" * 64
    assert "b" * 64 in "\n".join(plots.image_commands(pc, tmp_path, "aarch64"))


def _dockerfile(config: PaperkitConfig) -> str:
    builder = docker.make_builder(config)
    return render_dockerfile_content(package_manager="apt", commands=builder._build_commands)


def test_the_image_gets_a_plot_layer_only_with_plots(tmp_path: Path) -> None:
    with_plots = _dockerfile(_project(tmp_path))
    assert f"ENV {plots.VENV_VAR}={plots.IMAGE_VENV}" in with_plots
    assert f"COPY requirements.txt {plots.IMAGE_REQUIREMENTS}" in with_plots
    assert f"ENV UV_PYTHON_INSTALL_DIR={plots.IMAGE_PYTHONS}" in with_plots
    # After TeX Live, so projects with and without plots share those layers.
    assert with_plots.index("Install TeX Live") < with_plots.index("Plot environment")

    without = _dockerfile(PaperkitConfig())
    assert "uv" not in without.replace("xz-utils", "")
    assert plots.IMAGE_DIR not in without
    # Removing the layer gives the image a project without plots has.
    (tmp_path / "again").mkdir()
    config = _project(tmp_path / "again")
    config.plots = None
    assert _dockerfile(config) == without


def test_a_platform_reaches_the_from_line_and_the_arch(tmp_path: Path) -> None:
    config = _project(tmp_path)
    config.platform = "linux/arm64"
    dockerfile = _dockerfile(config)
    assert "FROM --platform=linux/arm64 ubuntu:26.04" in dockerfile
    assert "uv-aarch64-unknown-linux-gnu" in dockerfile
    assert docker.image_arch(config) == "aarch64"
    assert "FROM ubuntu:26.04" in _dockerfile(PaperkitConfig())


def test_a_baked_environment_must_match_the_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _project(tmp_path)
    venv = tmp_path / "venv"
    venv.mkdir()
    (venv / plots.STAMP).write_text(json.dumps({"key": "stale"}))
    monkeypatch.setenv(plots.VENV_VAR, str(venv))
    with pytest.raises(plots.PlotsError, match="does not match \\[plots\\].*rebuild the image"):
        plots.find_python(config)


def _fake_venv(venv: Path, config: PaperkitConfig, version: str) -> None:
    pc = config.plots
    assert pc is not None
    (venv / "bin").mkdir(parents=True)
    (venv / plots.STAMP).write_text(json.dumps({"key": plots.env_key(pc, config.root)}))
    python = venv / "bin" / "python"
    python.write_text(f"#!/bin/sh\necho {version}\n")
    python.chmod(0o755)


def test_the_interpreter_version_is_verified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _project(tmp_path)
    _fake_venv(tmp_path / "good", config, "3.14.4")
    monkeypatch.setenv(plots.VENV_VAR, str(tmp_path / "good"))
    assert plots.find_python(config) == tmp_path / "good" / "bin" / "python"

    _fake_venv(tmp_path / "other", config, "3.13.9")
    monkeypatch.setenv(plots.VENV_VAR, str(tmp_path / "other"))
    with pytest.raises(plots.PlotsError, match="is Python 3.13.9, not the declared 3.14.4"):
        plots.find_python(config)


def test_no_uv_on_the_host_is_a_refusal_not_a_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _project(tmp_path)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(plots.shutil, "which", lambda name: None)
    # A build's check does not create an environment; it reports there is none.
    assert plots.find_python(config, create=False) is None
    with pytest.raises(plots.PlotsError, match="will not fall back to another Python"):
        plots.find_python(config, create=True)


def test_an_existing_host_environment_is_reused_without_uv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _project(tmp_path)
    pc = config.plots
    assert pc is not None
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(plots.shutil, "which", lambda name: None)  # no uv, no network
    venv = plots.host_cache_dir() / plots.env_key(pc, tmp_path)[:16]
    _fake_venv(venv, config, "3.14.4")
    assert plots.find_python(config, create=False) == venv / "bin" / "python"


def test_a_failed_host_install_leaves_no_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _project(tmp_path)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(plots.shutil, "which", lambda name: "/usr/bin/uv")

    def fail(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 2, "", "error: no such CPython")

    monkeypatch.setattr(plots.subprocess, "run", fail)
    with pytest.raises(plots.PlotsError, match="(?s)could not prepare.*no such CPython") as error:
        plots.find_python(config)
    assert "uv python install 3.14.4" in str(error.value)
    assert not list(plots.host_cache_dir().glob("*"))


# ------------------------------------------------------------------------ run


def test_a_run_writes_the_figures_and_a_second_changes_nothing(tmp_path: Path) -> None:
    config = _project(tmp_path)
    first = _run(config)
    assert first.ok
    assert [f.status for f in first.files] == ["new", "new"]
    assert first.written == ["figures/one.pdf", "figures/two.pdf"]
    # The script saw the build timestamp and its own data.
    assert (tmp_path / "figures" / "one.pdf").read_text() == "data 1000000000"

    stamp = (tmp_path / "figures" / "one.pdf").stat().st_mtime_ns
    second = _run(config)
    assert [f.status for f in second.files] == ["identical", "identical"]
    assert second.written == []
    assert (tmp_path / "figures" / "one.pdf").stat().st_mtime_ns == stamp


def test_names_select_entries(tmp_path: Path) -> None:
    config = _project(tmp_path)
    run = _run(config, "two")
    assert [e.entry.name for e in run.entries] == ["two"]
    assert not (tmp_path / "figures" / "one.pdf").exists()
    with pytest.raises(plots.PlotsError, match="unknown plot entry: three \\(known: one, two\\)"):
        _run(config, "three")


def test_a_check_never_touches_the_committed_files(tmp_path: Path) -> None:
    config = _project(tmp_path)
    _run(config)
    committed = tmp_path / "figures" / "one.pdf"
    committed.write_text("made with other versions")
    run = _run(config, check=True)
    assert [(f.path, f.status) for f in run.files] == [
        ("figures/one.pdf", "differs"),
        ("figures/two.pdf", "identical"),
    ]
    assert committed.read_text() == "made with other versions"
    assert run.written == []
    # The regenerated file is kept aside for a side-by-side look.
    kept = tmp_path / "out" / plots.CHECK_DIR / "figures" / "one.pdf"
    assert run.kept == tmp_path / "out" / plots.CHECK_DIR
    assert kept.read_text() == "data 1000000000"

    committed.write_text("data 1000000000")
    assert _run(config, check=True).kept is None
    assert not (tmp_path / "out" / plots.CHECK_DIR).exists()  # a stale copy is cleared


def test_a_failing_entry_means_nothing_is_copied_back(tmp_path: Path) -> None:
    config = _project(tmp_path)
    pc = config.plots
    assert pc is not None
    (tmp_path / "plots" / "broken.py").write_text("import sys\nsys.exit('no data')\n")
    pc.entries[1].script = "plots/broken.py"
    run = _run(config)
    assert not run.ok
    assert run.entries[0].ok
    assert run.entries[1].returncode == 1
    assert "no data" in run.entries[1].output
    assert run.entries[1].files[0].status == "missing"
    assert run.written == []
    assert not (tmp_path / "figures" / "one.pdf").exists()


def test_an_undeclared_file_is_reported_and_stays_out_of_the_tree(tmp_path: Path) -> None:
    config = _project(tmp_path)
    pc = config.plots
    assert pc is not None
    pc.entries[0].args.append("figures/surprise.pdf")
    run = _run(config)
    assert run.undeclared == ["figures/surprise.pdf"]
    assert not (tmp_path / "figures" / "surprise.pdf").exists()


def test_leftovers_are_found_unless_ignored(tmp_path: Path) -> None:
    config = _project(tmp_path)
    pc = config.plots
    assert pc is not None
    for name in ("draft-old.pdf", "dropped.pdf", "notes.txt", ".gitkeep"):
        (tmp_path / "figures" / name).write_text("x")
    # Same suffix as the declared outputs, next to them, produced by nobody.
    assert plots.find_leftovers(tmp_path, pc) == ["figures/draft-old.pdf", "figures/dropped.pdf"]
    pc.ignore = ["figures/draft-*.pdf"]
    assert plots.find_leftovers(tmp_path, pc) == ["figures/dropped.pdf"]


def test_outputs_no_source_mentions_are_noted(tmp_path: Path) -> None:
    run = _run(_project(tmp_path))
    assert run.unused == ["figures/two.pdf"]  # paper.tex includes figures/one only


def test_the_shadow_links_what_holds_no_output(tmp_path: Path) -> None:
    config = _project(tmp_path)
    pc = config.plots
    assert pc is not None
    (tmp_path / "figures" / "one.pdf").write_text("committed")
    (tmp_path / "figures" / "sibling.pdf").write_text("committed sibling")
    (tmp_path / "out").mkdir()
    (tmp_path / ".git").mkdir()
    shadow = tmp_path.parent / f"{tmp_path.name}-shadow"
    plots.make_shadow(tmp_path, shadow, pc, skip={".git", "out"})
    assert (shadow / "plots").is_symlink()  # no output inside: a link, however large
    assert (shadow / "figures").is_dir() and not (shadow / "figures").is_symlink()
    assert not (shadow / "figures" / "one.pdf").exists()  # declared outputs start absent
    sibling = shadow / "figures" / "sibling.pdf"
    assert sibling.read_text() == "committed sibling" and not sibling.is_symlink()
    assert not (shadow / "out").exists() and not (shadow / ".git").exists()


def test_entry_environment_is_layered_over_the_fixed_one(tmp_path: Path) -> None:
    config = _project(tmp_path)
    pc = config.plots
    assert pc is not None
    pc.entries[0].env = {"EXTRA": " and more"}
    _run(config, "one")
    assert (tmp_path / "figures" / "one.pdf").read_text() == "data 1000000000 and more"


def test_the_fixed_environment() -> None:
    from paperkit import reproducible

    env = plots.run_environment(reproducible.SourceDate(42, "config"), Path("/scratch"))
    assert env == {
        "SOURCE_DATE_EPOCH": "42",
        "PYTHONHASHSEED": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
        "TZ": "UTC",
        "MPLBACKEND": "Agg",
        "MPLCONFIGDIR": "/scratch",
    }


# ---------------------------------------------------------------------- check


def test_the_check_row(tmp_path: Path) -> None:
    config = _project(tmp_path)
    _run(config)
    clean = summarize_plot_run(_run(config, check=True))
    assert clean.status == CheckStatus.CLEAN
    assert clean.messages[0] == "2/2 identical to the committed figures"
    assert clean.messages[1] == "note: figures/two.pdf is not used by any source file"

    (tmp_path / "figures" / "one.pdf").write_text("other bytes")
    (tmp_path / "figures" / "old.pdf").write_text("x")
    differs = summarize_plot_run(_run(config, check=True))
    assert differs.status == CheckStatus.WARNING
    assert differs.messages[0] == "1/2 identical to the committed figures"
    assert any(m.startswith("figures/one.pdf differs: committed ") for m in differs.messages)
    assert "figures/old.pdf is committed but no entry produces it" in differs.messages
    assert any("regenerated copies kept in" in m for m in differs.messages)


def test_a_failing_script_is_an_error_row(tmp_path: Path) -> None:
    config = _project(tmp_path)
    pc = config.plots
    assert pc is not None
    (tmp_path / "plots" / "make.py").write_text("raise SystemExit('boom')\n")
    row = summarize_plot_run(_run(config, check=True))
    assert row.status == CheckStatus.ERROR
    assert row.messages[0] == "a plot script failed"
    assert "one: plots/make.py exited 1" in row.messages
    assert "one: did not produce figures/one.pdf" in row.messages


def test_the_build_check_is_opt_in_and_skips_without_an_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _project(tmp_path)
    assert project_plot_checks(config) == []  # [checks] plots is off by default
    config.checks.plots = True
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    (row,) = project_plot_checks(config)
    assert row.status == CheckStatus.SKIPPED
    assert "no plot environment here" in row.messages[0]

    monkeypatch.setattr(plots, "find_python", lambda config, create=True: Path(sys.executable))
    assert check_plots(config).status == CheckStatus.WARNING  # nothing committed yet
    _run(config)
    assert check_plots(config).status == CheckStatus.CLEAN


# ------------------------------------------------------------------------ CLI


def _cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *args: str) -> tuple[int, str]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(plots, "find_python", lambda config, create=True: Path(sys.executable))
    result = CliRunner().invoke(main, ["plot", "--no-docker", *args])
    return result.exit_code, result.output


def test_plot_then_check_from_the_command_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path)
    code, output = _cli(tmp_path, monkeypatch)
    assert code == 0
    assert "created" in output and "2/2 figure(s) written" in output

    code, output = _cli(tmp_path, monkeypatch, "--check")
    assert code == 0
    assert "2/2 figure(s) identical to the committed ones" in output

    (tmp_path / "figures" / "two.pdf").write_text("other bytes")
    code, output = _cli(tmp_path, monkeypatch, "--check")
    assert code == 1
    assert "differs" in output and "1/2 figure(s) differ" in output
    assert "committed   sha256" in output and "regenerated sha256" in output
    assert (tmp_path / "figures" / "two.pdf").read_text() == "other bytes"

    code, output = _cli(tmp_path, monkeypatch, "two")
    assert code == 0 and "updated" in output


def test_strict_fails_on_a_leftover(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _project(tmp_path)
    _cli(tmp_path, monkeypatch)
    (tmp_path / "figures" / "old.pdf").write_text("x")
    code, output = _cli(tmp_path, monkeypatch, "--check")
    assert code == 0 and "figures/old.pdf is committed but no entry produces it" in output
    code, _ = _cli(tmp_path, monkeypatch, "--check", "--strict")
    assert code == 1


def test_plot_without_a_plots_section(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".paperkit.toml").write_text('[project]\nmain = "paper"\n')
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(main, ["plot"])
    assert result.exit_code == 1
    assert "No [plots] section" in result.output


def test_bad_pins_stop_the_command_before_docker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path)
    (tmp_path / "plots" / "requirements.txt").write_text("matplotlib>=3\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(docker, "build_image", lambda *a, **k: pytest.fail("image built"))
    result = CliRunner().invoke(main, ["plot"])
    assert result.exit_code == 1
    assert "is not an exact pin" in result.output
    assert os.listdir(tmp_path / "figures") == []
