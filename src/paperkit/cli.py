# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""Click CLI entry point for paperkit."""

import io
import json
import os
import platform
import shlex
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import redirect_stdout
from pathlib import Path

import click

from paperkit import __version__, reproducible, texlive, trace, typst
from paperkit import bibtidy as tidy_tool  # `bibtidy` is the command below
from paperkit.config import PaperkitConfig, load_config

# ANSI
_BOLD = "\033[1m"
_DIM = "\033[2m"
_CYAN = "\033[36m"
_RESET = "\033[0m"


def _header(msg: str) -> str:
    return f"{_BOLD}{_CYAN}{msg}{_RESET}"


@click.group()
@click.version_option(__version__, "-V", "--version", prog_name="paperkit")
@click.option(
    "--config",
    "config_path",
    type=click.Path(exists=True, path_type=Path),  # type: ignore[type-var]
    default=None,
    help="Path to .paperkit.toml (default: auto-detect)",
)
@click.option(
    "-v",
    "--verbose",
    is_flag=True,
    help="Show each command paperkit runs, Docker and the tools inside",
)
@click.pass_context
def main(ctx: click.Context, config_path: Path | None, verbose: bool) -> None:
    """paperkit: reproducible builds and pre-submission checks for research papers."""
    ctx.ensure_object(dict)
    ctx.obj["config_path"] = config_path
    ctx.obj["verbose"] = verbose
    if verbose:
        # Read by every tool call, here, in the workers and in the container.
        trace.enable()


_STAGE_HELP = "Apply the page limits of this stage ([page_limits.stages.NAME])"


def _get_config(ctx: click.Context, stage: str | None = None) -> PaperkitConfig:
    """Load the project config, or exit with the problem rather than a traceback.

    A wrong `[profile] name` fails here too, since the loader resolves the
    profile for its defaults before anything else.
    """
    try:
        config = load_config(ctx.obj.get("config_path"), stage=stage)
    except (ValueError, FileNotFoundError) as e:
        click.echo(f"error: {e}", err=True)
        sys.exit(1)
    return config


def _config_path(ctx: click.Context) -> Path:
    """The .paperkit.toml in use, for commands that edit it."""
    from paperkit.config import find_config

    return ctx.obj.get("config_path") or find_config()


def _default_jobs() -> int:
    return os.cpu_count() or 1


def _resolve_targets(config: PaperkitConfig, names: tuple[str, ...]) -> list[str]:
    """Map NAMES (with or without .tex) to entries of config.mains.

    With no names, returns all of config.mains. Exits with an error listing
    the known mains when a name doesn't match any of them.
    """
    if not names:
        return list(config.mains)
    suffix = config.main_suffix
    targets = [n[: -len(suffix)] if n.endswith(suffix) else n for n in names]
    unknown = [t for t in targets if t not in config.mains]
    if unknown:
        click.echo(f"Unknown main(s): {', '.join(unknown)}")
        click.echo(f"Known mains: {', '.join(config.mains)}")
        sys.exit(1)
    return targets


@main.command()
@click.argument("names", nargs=-1)
@click.option("--no-docker", is_flag=True, help="Build on host instead of in Docker")
@click.option(
    "--jobs",
    "-j",
    type=int,
    default=None,
    help=f"Parallel build workers (default: cpu_count = {_default_jobs()})",
)
@click.option(
    "--strict",
    is_flag=True,
    help="Also fail on warnings, skipped checks and page-limit overruns",
)
@click.option("--stage", default=None, metavar="NAME", help=_STAGE_HELP)
@click.pass_context
def build(
    ctx: click.Context,
    names: tuple[str, ...],
    no_docker: bool,
    jobs: int | None,
    strict: bool,
    stage: str | None,
) -> None:
    """Build the paper PDF (loops over config.mains).

    With no NAMES, builds every main in config.mains. NAMES may be given with
    or without the .tex extension; each must be one of config.mains. Building
    a single main prints the full detailed report instead of the summary table.
    """
    config = _get_config(ctx, stage)
    # config.mains keeps every target: bibliography checks look at the targets
    # not being built too, when they share a bib file.
    targets = _resolve_targets(config, names)
    # Precedence: CLI --jobs > [build] jobs in .paperkit.toml > cpu_count.
    if jobs and jobs > 0:
        n_jobs = jobs
    elif config.jobs and config.jobs > 0:
        n_jobs = config.jobs
    else:
        n_jobs = _default_jobs()

    if no_docker:
        _build_host(config, targets, jobs=n_jobs, strict=strict)
    else:
        _build_docker(
            config,
            targets,
            names,
            jobs=n_jobs,
            strict=strict,
            verbose=ctx.obj["verbose"],
        )


@main.command()
@click.pass_context
def shell(ctx: click.Context) -> None:
    """Open an interactive bash shell in the Docker container."""
    from paperkit.docker import build_image, run_in_docker

    config = _get_config(ctx)
    verbose = ctx.obj["verbose"]

    click.echo(_header("\U0001f433 Building Docker image ..."))
    build_image(config, verbose=verbose)
    click.echo(_header("\U0001f4bb Opening shell (project mounted at /paper) ..."))
    # The image has no git: hand over the timestamp, so a build started by
    # hand in the shell is pinned like one started from outside.
    source_date = reproducible.resolve(config.source_date_epoch, config.root)
    run_in_docker(
        config,
        "bash",
        interactive=True,
        verbose=verbose,
        env=reproducible.container_env(source_date),
    )


@main.command()
@click.option("-q", "--quiet", is_flag=True, help="Print the image tag on stdout, nothing else")
@click.option(
    "--dockerfile",
    is_flag=True,
    help="Print the Dockerfile that would be built, and build nothing",
)
@click.option("--no-cache", is_flag=True, help="Rebuild every layer (docker build --no-cache)")
@click.option("--pull", is_flag=True, help="Fetch the newest base image (docker build --pull)")
@click.pass_context
def image(ctx: click.Context, quiet: bool, dockerfile: bool, no_cache: bool, pull: bool) -> None:
    """Build the project's Docker image and stop there.

    The image is the one `paperkit build` runs in: described by
    .paperkit.toml, tagged with [docker] image_name. For a pipeline whose
    first job builds and pushes the image and whose second job runs in it:

        docker tag "$(paperkit image -q)" registry/name:latest

    With -q the tag is all that reaches stdout; with -q and -v the build
    output goes to stderr. Tagging for a registry and pushing stay with the
    caller.
    """
    from paperkit.docker import build_image, render_dockerfile

    config = _get_config(ctx)
    if dockerfile:
        click.echo(render_dockerfile(config), nl=False)
        return
    if not quiet:
        click.echo(_header("\U0001f433 Building Docker image ..."))
    tag = build_image(
        config,
        verbose=ctx.obj["verbose"],
        no_cache=no_cache,
        pull=pull,
        stdout_is_data=quiet,
    )
    click.echo(tag if quiet else f"  \033[32m\u2714\033[0m {tag}")


def _run_one(config: PaperkitConfig, main: str) -> dict:
    """Worker entry: build one main + run checks, capturing per-build output.

    Top-level function so it can be pickled by ProcessPoolExecutor. Returned
    dict bundles BuildResult, check results, env info, and the captured
    stdout that build_paper would have printed live.
    """
    from paperkit.builder import build_paper
    from paperkit.checks import run_all_checks
    from paperkit.report import get_environment_info

    buf = io.StringIO()
    with redirect_stdout(buf):
        result = build_paper(config, main)
        check_results = run_all_checks(config, result) if result.log or result.pdf else []
        env_info = get_environment_info(config, result) if result.log else {}
    return {
        "main": main,
        "result": result,
        "checks": check_results,
        "env_info": env_info,
        "captured": buf.getvalue(),
    }


def _build_host(
    config: PaperkitConfig,
    targets: list[str],
    jobs: int = 1,
    strict: bool = False,
) -> None:
    """Build *targets* directly on the host (parallel by default for several)."""
    from paperkit.bibliography import project_bib_checks
    from paperkit.builder import BuildResult, build_paper
    from paperkit.checks import CheckResult, project_plot_checks, run_all_checks
    from paperkit.report import (
        exit_code,
        get_environment_info,
        print_multi_summary,
        print_report,
    )

    n = len(targets)
    runs: list[tuple[str, BuildResult, list[CheckResult]]] = []

    # Single target: keep the existing chatty flow (live "[k/4]" pass markers + full report).
    if n == 1:
        main = targets[0]
        click.echo(_header(f"\U0001f4c4 Building {main}{config.main_suffix} ..."))
        result = build_paper(config, main)
        if result.success:
            env_info = get_environment_info(config, result)
            bib_results = project_bib_checks(config, {main: result}, focus=[main])
            bib_results += project_plot_checks(config)
            check_results = run_all_checks(config, result, bib_results)
            print_report(result, check_results, env_info=env_info)
            runs.append((main, result, check_results))
            sys.exit(exit_code(check_results, strict=strict))
        else:
            runs.append((main, result, []))
            sys.exit(1)
        return

    # Multi-main: pool workers, lightweight progress, summary at the end.
    effective_jobs = max(1, min(jobs, n))
    click.echo(_header(f"\U0001f4c4 Building {n} project(s) (jobs={effective_jobs}) ..."))

    if effective_jobs == 1:
        # Sequential fallback: same as parallel path but without the pool.
        for completed, main in enumerate(targets, start=1):
            buf = io.StringIO()
            with redirect_stdout(buf):
                result = build_paper(config, main)
                checks = run_all_checks(config, result) if result.log or result.pdf else []
            _emit_progress(completed, n, main, result.success, buf.getvalue())
            runs.append((main, result, checks))
    else:
        results_by_main: dict[str, tuple[str, BuildResult, list[CheckResult]]] = {}
        with ProcessPoolExecutor(max_workers=effective_jobs) as ex:
            futs = {ex.submit(_run_one, config, m): m for m in targets}
            for completed, fut in enumerate(as_completed(futs), start=1):
                payload = fut.result()
                main = payload["main"]
                result = payload["result"]
                checks = payload["checks"]
                _emit_progress(completed, n, main, result.success, payload["captured"])
                results_by_main[main] = (main, result, checks)
        # Reorder by target order for the summary table.
        runs = [results_by_main[m] for m in targets if m in results_by_main]

    print()
    built = {m: r for m, r, _ in runs if r.success}
    failed = {m for m, r, _ in runs if not r.success}
    shared = project_bib_checks(config, built, focus=targets, failed=failed)
    shared += project_plot_checks(config)
    print_multi_summary(runs, shared)

    every_target_built = all(r.success for _, r, _ in runs)
    all_results = [cr for _, _, checks in runs for cr in checks] + shared
    sys.exit(exit_code(all_results, strict=strict, built=every_target_built))


def _emit_progress(k: int, n: int, main: str, success: bool, captured: str) -> None:
    """One-line completion marker; on failure also flush the captured per-build output."""
    width = len(str(n))
    marker = "\033[32m\u2714\033[0m" if success else "\033[31m\u2718\033[0m"
    click.echo(f"  [{k:>{width}}/{n}] {marker} {main}")
    if captured and (not success or trace.enabled()):
        click.echo(captured.rstrip("\n"))


def _build_docker(
    config: PaperkitConfig,
    targets: list[str],
    names: tuple[str, ...] = (),
    jobs: int = 1,
    strict: bool = False,
    verbose: bool = False,
) -> None:
    """Build inside a Docker container; the inner CLI invocation does the looping."""
    from paperkit.docker import build_image, run_in_docker

    click.echo(_header("\U0001f433 Building Docker image ..."))
    build_image(config, verbose=verbose)

    n = len(targets)
    label = f"{n} project(s)" if n != 1 else f"{targets[0]}{config.main_suffix}"
    click.echo(_header(f"\U0001f4c4 Building {label} in Docker ..."))
    # The image has no git, so resolve the build timestamp here and pass it in;
    # the inner paperkit then takes it from the environment.
    source_date = reproducible.resolve(config.source_date_epoch, config.root)
    if source_date.warning:
        click.echo(f"  {_DIM}warning: {source_date.warning}{_RESET}")
    # The inner invocation re-reads .paperkit.toml, so pass the selection along.
    rc = run_in_docker(
        config,
        f"{_inner()} build --no-docker --jobs {jobs}"
        f"{' --strict' if strict else ''}{_stage_arg(config)}{_shell_args(names)}",
        verbose=verbose,
        env=reproducible.container_env(source_date),
    )
    if rc:
        sys.exit(rc)


def _inner() -> str:
    """The paperkit to run inside the container: as verbose as this one."""
    return "paperkit -v" if trace.enabled() else "paperkit"


def _stage_arg(config: PaperkitConfig) -> str:
    """The stage in use, for the paperkit inside the container."""
    return f" --stage {shlex.quote(config.stage)}" if config.stage else ""


def _shell_args(args: tuple[str, ...]) -> str:
    """Arguments quoted for the shell command run inside the container."""
    return "".join(f" {shlex.quote(a)}" for a in args)


@main.command()
@click.argument("names", nargs=-1)
@click.option("--no-docker", is_flag=True, help="Run checks on host instead of in Docker")
@click.option(
    "--strict",
    is_flag=True,
    help="Also fail on warnings, skipped checks and page-limit overruns",
)
@click.option("--stage", default=None, metavar="NAME", help=_STAGE_HELP)
@click.pass_context
def check(
    ctx: click.Context,
    names: tuple[str, ...],
    no_docker: bool,
    strict: bool,
    stage: str | None,
) -> None:
    """Run checks on existing build output and print full per-main reports.

    With no NAMES, checks every main in config.mains. NAMES may be given with
    or without the .tex extension; each must be one of config.mains. Checks
    run in the Docker image by default, so their tools (pdffonts,
    bibtex-tidy, ...) are the ones the build used, not the host's.
    """
    config = _get_config(ctx, stage)
    targets = _resolve_targets(config, names)

    if no_docker:
        _check_host(config, targets, strict=strict)
    else:
        _check_docker(config, names, strict=strict, verbose=ctx.obj["verbose"])


def _check_docker(
    config: PaperkitConfig,
    names: tuple[str, ...],
    strict: bool = False,
    verbose: bool = False,
) -> None:
    """Run `paperkit check` inside the container."""
    from paperkit.docker import build_image, run_in_docker

    click.echo(_header("\U0001f433 Building Docker image ..."))
    build_image(config, verbose=verbose)
    rc = run_in_docker(
        config,
        f"{_inner()} check --no-docker{' --strict' if strict else ''}"
        f"{_stage_arg(config)}{_shell_args(names)}",
        verbose=verbose,
    )
    if rc:
        sys.exit(rc)


def _check_host(config: PaperkitConfig, targets: list[str], strict: bool = False) -> None:
    """Run checks on the host, with the host's tools."""
    from paperkit.bibliography import project_bib_checks
    from paperkit.builder import BuildResult
    from paperkit.checks import CheckResult, project_plot_checks, run_all_checks
    from paperkit.report import (
        exit_code,
        get_environment_info,
        print_multi_summary,
        print_report,
    )

    outputs: dict[str, BuildResult] = {}
    for main in targets:
        per_main_dir = config.root / config.output_dir / main
        log_path = per_main_dir / f"{main}.log"
        if not log_path.is_file():
            click.echo(
                f"No build output for '{main}' in {per_main_dir}/. Run 'paperkit build' first.",
            )
            continue
        outputs[main] = BuildResult(
            main=main,
            pdf=per_main_dir / f"{main}.pdf",
            log=log_path,
            blg=None if config.is_typst else per_main_dir / f"{main}.blg",
            aux=None if config.is_typst else per_main_dir / f"{main}.aux",
            cites=per_main_dir / f"{main}.cites" if config.is_typst else None,
            deps=per_main_dir / f"{main}.deps" if config.is_typst else None,
            output_dir=per_main_dir,
            success=True,
        )
    if not outputs:
        sys.exit(1)

    # With one target, its bibliography results go into its report; with
    # several, they are shown once for the project after the per-target reports.
    single = len(outputs) == 1
    bib_results = project_bib_checks(config, outputs, focus=list(outputs))
    bib_results += project_plot_checks(config)

    runs: list[tuple[str, BuildResult, list[CheckResult]]] = []
    for main, result in outputs.items():
        click.echo(_header(f"\U0001f50d Checking {main} ..."))
        env_info = get_environment_info(config, result)
        check_results = run_all_checks(config, result, bib_results if single else None)
        print_report(result, check_results, env_info=env_info)
        runs.append((main, result, check_results))

    if not single:
        print_multi_summary(runs, bib_results)

    all_results = [cr for _, _, checks in runs for cr in checks]
    if not single:
        all_results += bib_results
    sys.exit(exit_code(all_results, strict=strict))


@main.command(name="zip")
@click.option(
    "--bbl/--no-bbl",
    default=None,
    help="Include each main's compiled bibliography (default: [zip] include_bbl)",
)
@click.pass_context
def zip_cmd(ctx: click.Context, bbl: bool | None) -> None:
    """Create submission archive.

    --bbl adds <main>.bbl next to <main>.tex, for publishers that compile the
    sources without running BibTeX. The build output must be up to date.
    """
    config = _get_config(ctx)

    from paperkit.archive import MissingBblError, create_zip, print_zip_summary

    click.echo(_header("\U0001f4e6 Creating submission archive ..."))
    try:
        result = create_zip(config, include_bbl=bbl)
    except MissingBblError as e:
        click.echo(f"  {e}", err=True)
        sys.exit(1)
    for warning in result.warnings:
        click.echo(f"  {_DIM}warning: {warning}{_RESET}")
    print_zip_summary(result.path)


@main.command()
@click.argument("names", nargs=-1)
@click.option(
    "--check",
    "check_only",
    is_flag=True,
    help="Regenerate aside and compare with the committed figures; change nothing",
)
@click.option("--no-docker", is_flag=True, help="Use a uv environment on this host")
@click.option("--strict", is_flag=True, help="Also fail on warnings (leftover figures, ...)")
@click.pass_context
def plot(
    ctx: click.Context,
    names: tuple[str, ...],
    check_only: bool,
    no_docker: bool,
    strict: bool,
) -> None:
    """Regenerate the figures declared under [plots].

    With no NAMES, runs every [[plots.entry]] in order; NAMES selects some.
    The scripts run with the declared interpreter and the pinned packages,
    never another Python, in a shadow of the project: figures whose bytes
    changed are copied back, and only if every entry succeeded. --check
    copies nothing back; it reports each figure as identical or not and
    exits 1 on a difference.
    """
    config = _get_config(ctx)
    if config.plots is None:
        click.echo("No [plots] section in .paperkit.toml; nothing to plot.", err=True)
        sys.exit(1)

    from paperkit import plots

    try:
        plots.select(config.plots, names)
        plots.read_pins(config.root / config.plots.requirements)
    except plots.PlotsError as e:
        click.echo(f"  {e}", err=True)
        sys.exit(1)

    # Said once, on the host: inside the container the timestamp arrives
    # through the environment and looks fixed.
    if config.source_date_epoch == "git" and reproducible.EPOCH_VAR not in os.environ:
        click.echo(
            f'  {_DIM}warning: [build] source_date_epoch is "git": a figure dated from '
            f"SOURCE_DATE_EPOCH changes with every commit; set a fixed date{_RESET}"
        )

    if no_docker:
        _plot_host(config, names, check_only, strict)
        return

    from paperkit.docker import build_image, run_in_docker

    click.echo(_header("\U0001f433 Building Docker image ..."))
    build_image(config, verbose=ctx.obj["verbose"])
    source_date = reproducible.resolve(config.source_date_epoch, config.root)
    if source_date.warning:
        click.echo(f"  {_DIM}warning: {source_date.warning}{_RESET}")
    rc = run_in_docker(
        config,
        f"{_inner()} plot --no-docker"
        f"{' --check' if check_only else ''}{' --strict' if strict else ''}{_shell_args(names)}",
        verbose=ctx.obj["verbose"],
        env=reproducible.container_env(source_date),
    )
    if rc:
        sys.exit(rc)


_PLOT_MARKS = {
    "identical": ("\033[32m", "identical"),
    "differs": ("\033[33m", "differs"),
    "new": ("\033[33m", "not committed"),
    "missing": ("\033[31m", "not produced"),
}


def _plot_host(
    config: PaperkitConfig, names: tuple[str, ...], check_only: bool, strict: bool
) -> None:
    """Run the plot entries with the environment of this machine or this image."""
    from paperkit import plots
    from paperkit.checks import CheckStatus, summarize_plot_run

    pc = config.plots
    if pc is None:
        return
    try:
        python = plots.find_python(config, create=True)
        if python is None:  # create=True makes one or raises
            raise plots.PlotsError("no plot environment")
        pins = plots.read_pins(config.root / pc.requirements)
        verb = "Checking" if check_only else "Generating"
        click.echo(
            _header(
                f"\U0001f4ca {verb} plots (CPython {pc.python}, "
                f"{len(pins.names)} pinned package(s), {platform.machine()}) ..."
            )
        )
        run = plots.run_plots(config, python, names, check=check_only)
    except plots.PlotsError as e:
        click.echo(f"  {e}", err=True)
        sys.exit(1)

    for entry_run in run.entries:
        ok = "\033[32m\u2714\033[0m" if entry_run.ok else "\033[31m\u2718\033[0m"
        click.echo(f"  {ok} {entry_run.entry.name}")
        for state in entry_run.files:
            color, label = _PLOT_MARKS[state.status]
            if state.path in run.written:
                label = "updated" if state.status == "differs" else "created"
            click.echo(f"      {color}{label:<13}{_RESET} {state.path}")
            if state.status == "differs":
                click.echo(
                    f"      {_DIM}committed   sha256 {state.committed_sha256}{_RESET}\n"
                    f"      {_DIM}regenerated sha256 {state.sha256}{_RESET}"
                )
        if entry_run.returncode == 0:
            trace.output(entry_run.output)
        if entry_run.returncode != 0:
            click.echo(f"      exited {entry_run.returncode}")
            for line in entry_run.output.splitlines()[-15:]:
                click.echo(f"      {_DIM}{line}{_RESET}")
    click.echo()

    summary = summarize_plot_run(run)
    for message in summary.messages[1:] if summary.status != CheckStatus.ERROR else []:
        click.echo(f"  {message}")
    if not run.ok:
        click.echo("  \U0001f4a5 A plot script failed; the working tree was not changed.")
        sys.exit(1)
    changed = run.changed
    total = len(run.files)
    if check_only:
        if changed:
            click.echo(
                f"  \u26a0\ufe0f  {len(changed)}/{total} figure(s) differ from the committed "
                f"ones ({platform.machine()}); the committed files were not touched."
            )
            sys.exit(1)
        click.echo(f"  \u2728 {total}/{total} figure(s) identical to the committed ones.")
    elif run.written:
        click.echo(f"  \u2705 {len(run.written)}/{total} figure(s) written, the rest unchanged.")
    else:
        click.echo(f"  \u2728 {total}/{total} figure(s) unchanged.")
    if strict and summary.status != CheckStatus.CLEAN:
        sys.exit(1)


@main.command()
@click.option("--no-docker", is_flag=True, help="Run on host instead of in Docker")
@click.option(
    "--sort/--no-sort",
    default=None,
    help="Sort entries by key and fields within entries "
    "(default: [checks] bibtex_tidy.sort, itself true)",
)
@click.option(
    "--force",
    is_flag=True,
    help="Tidy even if BibTeX finds a syntax error in the file",
)
@click.pass_context
def bibtidy(ctx: click.Context, no_docker: bool, sort: bool | None, force: bool) -> None:
    """Run bibtex-tidy on the bib file (in-place).

    --no-sort keeps the file's own entry and field order and applies the
    other defaults. Without the flag, [checks] bibtex_tidy.sort decides, so
    the tidiness check in `paperkit build` agrees with this command.

    BibTeX reads the file first, and a file with a syntax error is left
    untouched: the formatter is no judge of syntax, and can rewrite a
    malformed file with an entry missing. --force skips that.
    """
    config = _get_config(ctx)
    if sort is not None:
        config.checks.bibtex_tidy.sort = sort

    if no_docker:
        _tidy_host(config, force=force)
    else:
        _tidy_docker(config, verbose=ctx.obj["verbose"], force=force)


@main.command(name="tidy", hidden=True)
@click.option("--no-docker", is_flag=True)
@click.option("--sort/--no-sort", default=None)
@click.pass_context
def tidy(ctx: click.Context, no_docker: bool, sort: bool | None) -> None:
    """Deprecated alias for `bibtidy`."""
    click.echo("warning: 'paperkit tidy' is now 'paperkit bibtidy'.", err=True)
    ctx.invoke(bibtidy, no_docker=no_docker, sort=sort, force=False)


def _tidy_host(config: PaperkitConfig, force: bool = False) -> None:
    """Run bibtex-tidy directly on the host."""
    import shutil

    from paperkit.profiles import get_profile

    bib_path = config.root / config.bib if config.bib else None
    if not bib_path or not bib_path.is_file():
        click.echo(f"Bib file not found: {config.bib}")
        sys.exit(1)

    if not shutil.which("bibtex-tidy"):
        click.echo("bibtex-tidy not found. Install it with: npm install -g bibtex-tidy")
        sys.exit(1)

    profile = get_profile(config.profile_name)
    sort = config.checks.bibtex_tidy.sort
    tidy_args = profile.bibtex_tidy_args(sort=sort)

    # BibTeX reads the file first. bibtex-tidy is no judge of syntax: it
    # rewrites some malformed files with an entry missing and exits 0.
    errors = None if force else tidy_tool.syntax_errors(bib_path)
    if errors:
        click.echo(f"{config.bib} has a syntax error BibTeX stops at; left untouched:", err=True)
        for error in errors:
            click.echo(f"  {config.bib}, {error}", err=True)
        click.echo("Fix it and run again, or pass --force to tidy anyway.", err=True)
        sys.exit(1)

    how = "sorted" if sort else "unsorted"
    click.echo(_header(f"\U0001f9f9 Tidying {config.bib} ({how}) ..."))
    before = bib_path.read_text()
    proc = tidy_tool.run(tidy_args, bib_path)
    # A formatter changes how the file looks, not what it says. If entries
    # are gone or a @string moved behind its use, put the file back.
    problems = [] if force else tidy_tool.damage(before, bib_path.read_text())
    if problems:
        bib_path.write_text(before)
        click.echo(f"Tidying would damage {config.bib}; it was restored:", err=True)
        for problem in problems:
            click.echo(f"  {problem}", err=True)
        click.echo("Run with --no-sort, or pass --force to tidy anyway.", err=True)
        sys.exit(1)

    if proc.did_nothing:
        click.echo(f"{tidy_tool.DID_NOTHING}. {config.bib} is unchanged.", err=True)
        sys.exit(1)
    if proc.returncode != 0:
        click.echo(f"bibtex-tidy failed (exit {proc.returncode})")
        if proc.stderr:
            click.echo(proc.stderr)
        sys.exit(1)

    # Report results
    if proc.duplicates:
        click.echo(f"  {_DIM}Duplicates found:{_RESET}")
        for duplicate in proc.duplicates:
            click.echo(f"    {duplicate}")

    click.echo(f"  {_BOLD}\u2705 {config.bib} tidied{_RESET}")


def _tidy_docker(config: PaperkitConfig, verbose: bool = False, force: bool = False) -> None:
    """Run bibtex-tidy inside the Docker container."""
    from paperkit.docker import build_image, run_in_docker

    click.echo(_header("\U0001f433 Building Docker image ..."))
    build_image(config, verbose=verbose)

    click.echo(_header(f"\U0001f9f9 Tidying {config.bib} in Docker ..."))
    # The inner invocation re-reads .paperkit.toml, so pass the sort choice along.
    sort_flag = "--sort" if config.checks.bibtex_tidy.sort else "--no-sort"
    rc = run_in_docker(
        config,
        f"{_inner()} bibtidy --no-docker {sort_flag}{' --force' if force else ''}",
        verbose=verbose,
    )
    if rc:
        sys.exit(rc)


@main.command(name="texlive-update")
@click.option("--check", is_flag=True, help="Report the newest snapshot without editing the config")
@click.pass_context
def texlive_update(ctx: click.Context, check: bool) -> None:
    """Move [texlive] to the newest dated snapshot.

    Queries the snapshot archive, then rewrites `snapshot` and `tlpdb_sha512`
    in .paperkit.toml, leaving the rest of the file untouched. This is the
    only command that looks things up online; builds never do.
    """
    config_path = _config_path(ctx)
    click.echo(_header("\U0001f4c5 Looking up the newest TeX Live snapshot ..."))
    newest = texlive.latest_snapshot()
    if newest is None:
        click.echo("  no snapshot found (is the archive reachable?)", err=True)
        sys.exit(1)
    snapshot, digest = newest

    text = config_path.read_text()
    try:
        updated, previous = texlive.update_config_text(text, snapshot, digest)
    except ValueError as e:
        click.echo(f"  {e}", err=True)
        sys.exit(1)

    current = previous.get("snapshot", "")
    if current == snapshot:
        click.echo(f"  already on the newest snapshot ({snapshot})")
        return
    click.echo(f"  {current or 'unset'} -> {snapshot}")
    click.echo(f"  {_DIM}tlpdb_sha512 {digest}{_RESET}")
    if check:
        click.echo(f"  {_DIM}--check: {config_path.name} not modified{_RESET}")
        return
    config_path.write_text(updated)
    click.echo(f"  {_BOLD}\u2705 {config_path.name} updated{_RESET}; rebuild to pick it up")


def _init_typst(profile: str) -> None:
    """Write the template of a Typst project."""
    from paperkit.profiles import get_profile

    d = get_profile(profile).defaults()
    includes = "".join(f"    {json.dumps(i)},\n" for i in d["zip"]["include"])
    acks = json.dumps(d.get("page_limits", {}).get("ack_counts_as_content", False))
    template = f"""[project]
main = "main"                              # main file (without extension)
content_dirs = ["content"]
bib = "refs.bib"                           # .bib or Hayagriva .yml

[build]
engine = "typst"

[docker]
base_image = "ubuntu:26.04"
image_name = "paper-builder"

# The pinned compiler: the release this paperkit was verified with. Fonts
# come from the project and from typst's embedded set, never from the machine,
# so a build looks the same everywhere; list the Universe packages the paper
# imports so the image carries them and builds need no network.
[typst]
version = "{typst.KNOWN_GOOD_VERSION}"
fonts = []                                 # e.g. ["fonts"]
ignore_system_fonts = true
packages = []                              # e.g. ["@preview/charged-ieee:0.1.4"]
# packages_dir = "~/.local/share/typst/packages"   # a local namespace, mounted read-only

[checks]
non_ascii = true
trailing_whitespace = true
final_newline = true
unused_bib = true
unreferenced_floats = true
font_embedding = true
no_type3 = true
bibtex_tidy = {{ enabled = true, version = "{tidy_tool.KNOWN_GOOD_VERSION}" }}

# [page_limits]
# before_refs = 12
# ack_counts_as_content = {acks}

# What the "{profile}" profile ships; `paperkit zip` adds the exact files the
# last build read, from its dependency list.
[zip]
name = "main"
include = [
{includes}]

[profile]
name = "{profile}"
"""
    dest = Path.cwd() / ".paperkit.toml"
    if dest.exists():
        click.echo(f".paperkit.toml already exists at {dest}")
        sys.exit(1)
    dest.write_text(template)
    click.echo(f"\u2705 Created {dest}")


def _texlive_block(mode: str) -> str:
    """The [texlive] section `paperkit init` writes."""
    if mode == "distro":
        return """# TeX Live comes from the base image's texlive-* packages. Note that the
# distro minted and latexminted do not work together on ubuntu:26.04; switch
# to the snapshot below if you use minted.
[texlive]
source = "distro"
"""
    collections = ", ".join(f'"{c}"' for c in texlive.DEFAULT_COLLECTIONS)
    return f"""# TeX Live from a dated upstream snapshot: the same package set on every
# image rebuild, and a working minted. `paperkit texlive-update` moves this
# to a newer snapshot; `source = "distro"` uses the base image's packages.
[texlive]
source = "upstream"
snapshot = "{texlive.KNOWN_GOOD_SNAPSHOT}"
tlpdb_sha512 = "{texlive.KNOWN_GOOD_TLPDB_SHA512}"
scheme = "{texlive.DEFAULT_SCHEME}"
collections = [{collections}]
"""


def _profile_choices() -> list[str]:
    from paperkit.profiles import profile_names

    return profile_names()


@main.command()
@click.option(
    "--profile",
    type=click.Choice(_profile_choices()),
    default="acm",
    help="Venue profile the defaults come from (default: acm)",
)
@click.option(
    "--texlive",
    "texlive_mode",
    type=click.Choice(["snapshot", "distro"]),
    default="snapshot",
    help="TeX Live source for the new project (default: snapshot)",
)
@click.option(
    "--typst",
    "typst_mode",
    is_flag=True,
    help="A Typst project: engine typst, a [typst] section, and a typst-* profile",
)
def init(profile: str, texlive_mode: str, typst_mode: bool) -> None:
    """Generate a .paperkit.toml template.

    The values the profile would apply anyway are written out, so the file
    shows what a build will do instead of hiding it behind the profile name.
    """
    from paperkit.profiles import get_profile

    if typst_mode:
        if not profile.startswith("typst"):
            profile = "typst-acm" if profile == "acm" else f"typst-{profile}"
        _init_typst(profile)
        return

    d = get_profile(profile).defaults()
    passes = d.get("build", {}).get("passes", 3)
    includes = "".join(f"    {json.dumps(i)},\n" for i in d["zip"]["include"])
    include_bbl = json.dumps(d["zip"].get("include_bbl", False))
    acks = json.dumps(d.get("page_limits", {}).get("ack_counts_as_content", False))
    template = f"""[project]
main = "main"                              # main file (without extension)
content_dirs = ["content"]
bib = "references.bib"

[build]
engine = "pdflatex"
passes = {passes}
shell_escape = true
bibtex = true
output_dir = "out"

[docker]
base_image = "ubuntu:26.04"
image_name = "paper-builder"
extra_packages = []

{_texlive_block(texlive_mode)}
[checks]
non_ascii = true
trailing_whitespace = true
final_newline = true
unused_bib = true
unreferenced_floats = true
font_embedding = true
no_type3 = true
overfull_boxes = true
bibtex_tidy = {{ enabled = true, version = "{tidy_tool.KNOWN_GOOD_VERSION}" }}

# Page-count limits: leave fields unset to get an informational report only.
# Auto-detects the references and acknowledgments sections from the .aux file
# (English titles; override refs_pattern / ack_pattern if needed).
# With several targets these are the limits of the first one; another
# target gets its own under [page_limits.targets.NAME], or none.
# [page_limits]
# total = 14            # max total pages (incl. references)
# before_refs = 12      # content before references must fit in 12 pages
# before_ack = 13       # content before acknowledgments must fit in 13 pages
# ack_counts_as_content = {acks}   # true: acknowledgments count toward
#                                 # before_refs, as at venues that exempt
#                                 # only the references

# What the "{profile}" profile ships by default; patterns matching no file
# are skipped, so the class files only travel when the project carries them.
[zip]
name = "main"
include = [
{includes}]
exclude = ["*.aux", "*.log", "*.out", "*.blg", "*.bbl"]
# Ship each main's compiled bibliography (<main>.bbl) next to its .tex, for
# publishers that compile without running BibTeX.
include_bbl = {include_bbl}

[profile]
name = "{profile}"
"""
    dest = Path.cwd() / ".paperkit.toml"
    if dest.exists():
        click.echo(f".paperkit.toml already exists at {dest}")
        sys.exit(1)
    dest.write_text(template)
    click.echo(f"\u2705 Created {dest}")
