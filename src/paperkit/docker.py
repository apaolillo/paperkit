# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""Docker image building and container execution via pythainer."""

import contextlib
import importlib.metadata
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Generator
from pathlib import Path

from pythainer.builders import UbuntuDockerBuilder, render_dockerfile_content
from pythainer.runners import ConcreteDockerRunner

from paperkit import __version__, plots, texlive, typst
from paperkit.config import PLATFORMS, PaperkitConfig
from paperkit.profiles import BaseProfile

# Lines of captured build output shown when a quiet image build fails.
_FAILURE_TAIL_LINES = 30
_FAILURE_LINE_WIDTH = 200

CONTAINER_WORKDIR = Path("/paper")
CONTAINER_PAPERKIT = Path("/opt/paperkit")
# The home directory of whoever runs in the container. The container runs
# with the host's user id, so the output files are the user's own, and that
# id has no entry in the image: Docker then sets HOME=/, which only root can
# write. Tools that keep a cache under the home directory fail there
# (luaotfload: "no writeable cache path") unless the id happens to be the
# 1000 of the base image's own user.
CONTAINER_HOME = Path("/home/paperkit")

# Distro TeX packages (for [texlive] source = "distro"), always installed
# together so that switching engine (pdflatex <-> lualatex) or bibliography
# backend (bibtex <-> biber) does not require a Docker image rebuild.
_DISTRO_TEX_PACKAGES = [
    # TeX Live - all engines and common collections
    "texlive-latex-recommended",
    "texlive-latex-extra",
    "texlive-luatex",
    "texlive-xetex",
    "texlive-fonts-recommended",
    "texlive-fonts-extra",
    "texlive-bibtex-extra",
    "texlive-science",
    "texlive-pictures",
    "texlive-publishers",
    "texlive-plain-generic",
    "texlive-extra-utils",
    # Computer Modern as Type 1 in the T1 encoding. Debian ships it apart
    # from the texlive-* packages; without it, a document that selects T1
    # (fontenc, or a glyph OT1 lacks, such as llncs' keyword separator) gets
    # bitmap fonts, which the Type 3 check then reports. Upstream TeX Live
    # has it in collection-fontsrecommended.
    "cm-super",
    # Bibliography
    "biber",
    # minted's highlighter
    "python3-pygments",
]

# Tools paperkit itself needs, whatever the TeX Live source.
_TOOL_PACKAGES = [
    "python3-pip",
    "poppler-utils",
    "npm",
    "unzip",
    "pandoc",  # used by text_export to strip LaTeX from \title and \begin{abstract}
]

# paperkit source root: two levels up from this file (src/paperkit/ -> src/ -> repo root)
_PAPERKIT_SRC_ROOT = Path(__file__).resolve().parent.parent.parent
# What `pip install` needs from a source checkout (README and LICENSE are
# referenced by pyproject.toml). Copying only these keeps .git, .venv and
# working files out of the image and its layer cache.
_PAPERKIT_SRC_FILES = ("pyproject.toml", "README.md", "LICENSE", "src")


def _is_source_checkout() -> bool:
    """True when paperkit runs from a source tree rather than an installed wheel."""
    return all((_PAPERKIT_SRC_ROOT / name).exists() for name in _PAPERKIT_SRC_FILES)


def _is_index_install() -> bool:
    """True when this paperkit was installed from a package index.

    pip records where anything else came from (a git URL, a directory, a
    wheel file) in direct_url.json (PEP 610). Only an index install can be
    repeated in the image by version: any other may be unreleased code that
    still carries the number of the last release.
    """
    try:
        dist = importlib.metadata.distribution("paperkit")
    except importlib.metadata.PackageNotFoundError:
        return False
    return dist.read_text("direct_url.json") is None


def _installed_pyproject() -> str:
    """A minimal pyproject.toml for the installed package, from its metadata.

    An installed copy has its code and its metadata but not the file pip
    builds from; this is enough of one to install that same code elsewhere.
    """
    requires = importlib.metadata.requires("paperkit") or []
    # Requirements behind an extra are not what the installed copy runs with.
    dependencies = [r for r in requires if "extra ==" not in r]
    lines = [
        "[build-system]",
        'requires = ["hatchling"]',
        'build-backend = "hatchling.build"',
        "",
        "[project]",
        'name = "paperkit"',
        f'version = "{__version__}"',
        f"dependencies = {json.dumps(dependencies)}",
        "",
        "[project.scripts]",
        'paperkit = "paperkit.cli:main"',
        "",
        "[tool.hatch.build.targets.wheel]",
        'packages = ["src/paperkit"]',
    ]
    return "\n".join(lines) + "\n"


@contextlib.contextmanager
def _quiet_stdout_stderr(verbose: bool) -> Generator[None]:
    """Suppress both stdout and stderr unless verbose.

    pythainer prints [SHELL] lines to stdout; Docker BuildKit progress goes
    to stderr via inherited file descriptors in subprocess.check_call.
    """
    if verbose:
        yield
        return

    # Capture Python-level stdout (pythainer's print() calls)
    old_stdout = sys.stdout
    sys.stdout = io.StringIO()

    # Redirect OS-level stderr fd (Docker BuildKit output) to a temp file, so
    # the tail can be shown if the build fails.
    saved_stderr_fd = os.dup(2)
    with tempfile.TemporaryFile() as captured:
        os.dup2(captured.fileno(), 2)
        try:
            yield
        except BaseException:
            os.dup2(saved_stderr_fd, 2)
            captured.seek(0)
            tail = captured.read().decode(errors="replace").splitlines()[-_FAILURE_TAIL_LINES:]
            # BuildKit echoes whole RUN commands; cut those so the error stays readable.
            print("\n".join(line[:_FAILURE_LINE_WIDTH] for line in tail), file=sys.stderr)
            raise
        finally:
            sys.stdout = old_stdout
            os.dup2(saved_stderr_fd, 2)
            os.close(saved_stderr_fd)


@contextlib.contextmanager
def _quiet_stdout(verbose: bool) -> Generator[None]:
    """Suppress only stdout (pythainer's [SHELL] lines) unless verbose."""
    if verbose:
        yield
        return

    old_stdout = sys.stdout
    sys.stdout = io.StringIO()
    try:
        yield
    finally:
        sys.stdout = old_stdout


@contextlib.contextmanager
def _stdout_to_stderr() -> Generator[None]:
    """Send what the build prints on stdout to stderr instead.

    For a caller whose own stdout is data (the image tag): the build's
    command lines still show, on the stream where its progress already goes.
    """
    old_stdout = sys.stdout
    sys.stdout = sys.stderr
    try:
        yield
    finally:
        sys.stdout = old_stdout


def render_dockerfile(config: PaperkitConfig) -> str:
    """The Dockerfile `build_image` would build, without building anything.

    Its COPY lines refer to the build context paperkit assembles (its own
    source or package, a [plots] requirements file), so this is for reading
    and comparing, not for `docker build` by hand.
    """
    builder = make_builder(config)
    return str(render_dockerfile_content(package_manager="apt", commands=builder._build_commands))


def build_image(
    config: PaperkitConfig,
    verbose: bool = False,
    no_cache: bool = False,
    pull: bool = False,
    stdout_is_data: bool = False,
) -> str:
    """Build the Docker image and return its tag.

    *no_cache* rebuilds every layer and *pull* asks for the newest base
    image, both as `docker build` means them. With *stdout_is_data* nothing
    the build prints reaches stdout, whatever *verbose* says.
    """
    tl = config.texlive
    if tl.source == "upstream" and not texlive.is_pinned(tl):
        print(
            'warning: [texlive] source = "upstream" without snapshot, year or repository '
            f"installs from the live CTAN repository ({texlive.LIVE_REPOSITORY}); "
            'rebuilds will pick up newer packages. Set snapshot = "YYYY-MM-DD" to pin it.',
            file=sys.stderr,
        )

    builder = make_builder(config)
    extra = (["--no-cache"] if no_cache else []) + (["--pull"] if pull else [])
    if extra:
        # pythainer has no parameter for build options; they go right after
        # `docker build`, ahead of the arguments it composes.
        compose = builder.get_build_commands

        def with_options(*args: object, **kwargs: object) -> list[str]:
            command = compose(*args, **kwargs)
            return [*command[:2], *extra, *command[2:]]

        builder.get_build_commands = with_options

    # Suppress both stdout ([SHELL] lines) and stderr (BuildKit progress)
    try:
        with contextlib.ExitStack() as stack:
            if stdout_is_data:
                stack.enter_context(_stdout_to_stderr())
            stack.enter_context(_quiet_stdout_stderr(verbose))
            builder.build()
    except subprocess.CalledProcessError:
        print(
            f"Docker image build failed ({config.image_name}); see output above.",
            file=sys.stderr,
        )
        sys.exit(1)
    return config.image_name


# Everything paperkit needs beside the compiler; pandoc is for the LaTeX text export.
_TYPST_TOOL_PACKAGES = [p for p in _TOOL_PACKAGES if p != "pandoc"]
_TYPST_PREREQS = ["ca-certificates", "curl", "xz-utils", "fontconfig"]
_RUST_PREREQS = ["build-essential", "pkg-config", "libssl-dev", "git"]
_IMAGE_FONT_DIRS = ["/usr/share/fonts", "/usr/share/texmf/fonts"]


def _typst_layers(
    builder: UbuntuDockerBuilder, config: PaperkitConfig, profile: BaseProfile
) -> None:
    """The image of a Typst project: no TeX Live, a pinned typst, its packages.

    Layers go from the most stable to the most project-specific, so a change
    to the declared packages does not reinstall the compiler.
    """
    tc = config.typst
    builder.desc("Install tools and profile packages")
    builder.add_packages(_TYPST_PREREQS + _TYPST_TOOL_PACKAGES + profile.docker_packages())
    builder.space()

    if tc.build_from_source:
        builder.desc("Install a Rust toolchain to build typst from source")
        builder.add_packages(_RUST_PREREQS)
        builder.run("curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal")
        builder.env("PATH", "/root/.cargo/bin:${PATH}")
        builder.space()

    builder.desc(f"Install typst {tc.version}" + (" from source" if tc.build_from_source else ""))
    builder.run_multiple(typst.install_commands(tc, image_arch(config)))
    # Fonts installed into the image (profile and extra packages) are part of
    # the pinned environment, unlike a host's: make them visible to a build
    # that otherwise ignores system fonts. Debian puts font packages under
    # /usr/share/fonts, and the TeX ones (TeX Gyre among them) under texmf.
    builder.run(f"mkdir -p {' '.join(_IMAGE_FONT_DIRS)}")
    builder.env("TYPST_FONT_PATHS", ":".join(_IMAGE_FONT_DIRS))
    builder.space()

    # Declared packages are fetched into the image's cache; the container's
    # user must be able to write there too, for an import nobody declared.
    builder.desc("Typst package directories")
    builder.env("TYPST_PACKAGE_PATH", typst.PACKAGE_PATH)
    builder.env("TYPST_PACKAGE_CACHE_PATH", typst.PACKAGE_CACHE_PATH)
    builder.run(f"mkdir -p {typst.PACKAGE_PATH} {typst.PACKAGE_CACHE_PATH}")
    if tc.packages:
        builder.run_multiple(typst.predownload_commands(tc.packages))
    builder.run(f"chmod -R a+rwX {typst.PACKAGE_CACHE_PATH} && chmod -R a+rX {typst.PACKAGE_PATH}")
    builder.space()


def image_arch(config: PaperkitConfig) -> str:
    """Architecture of the image: [docker] platform if set, else this machine's."""
    if config.platform:
        return PLATFORMS[config.platform]
    return typst.host_arch()


def _plots_layers(builder: UbuntuDockerBuilder, config: PaperkitConfig) -> None:
    """uv, the declared CPython and the pinned packages, baked into the image.

    The requirements file is copied in, so the layer's cache key is its
    content plus the [plots] pins: it rebuilds when they change and only then.
    """
    pc = config.plots
    if pc is None:
        return
    builder.desc("Prerequisites for the plot environment")
    builder.add_packages(["ca-certificates", "curl"])
    builder.space()

    builder.desc(f"Plot environment (uv {pc.uv}, CPython {pc.python}, {pc.requirements})")
    builder.env("UV_PYTHON_INSTALL_DIR", plots.IMAGE_PYTHONS)
    builder.env("UV_LINK_MODE", "copy")
    builder.copy(
        source=config.root / pc.requirements,
        destination=Path(plots.IMAGE_REQUIREMENTS),
    )
    builder.run_multiple(plots.image_commands(pc, config.root, image_arch(config)))
    builder.env(plots.VENV_VAR, plots.IMAGE_VENV)
    builder.space()


def make_builder(config: PaperkitConfig) -> UbuntuDockerBuilder:
    """Assemble the image definition (Dockerfile + build context) for *config*."""
    from paperkit.profiles import get_profile

    profile = get_profile(config.profile_name)
    tl = config.texlive

    builder = UbuntuDockerBuilder(
        tag=config.image_name,
        # The base tag ends up in the FROM line as it is, which is where a
        # platform goes; the whole image, TeX Live included, is then built
        # for it.
        ubuntu_base_tag=(
            f"--platform={config.platform} {config.base_image}"
            if config.platform
            else config.base_image
        ),
    )
    builder.space()

    # Run apt-get / dpkg without interactive prompts. Without this, packages
    # whose postinst scripts call debconf (e.g. ttf-mscorefonts-installer)
    # try the Dialog/Readline/Teletype frontends and fail in BuildKit because
    # there's no TTY.
    builder.env("DEBIAN_FRONTEND", "noninteractive")
    builder.space()

    if config.is_typst:
        _typst_layers(builder, config, profile)
    elif tl.source == "upstream":
        # Prerequisites and TeX Live get their own layers ahead of the tools,
        # so the (large) TeX Live layer only rebuilds when [texlive] changes.
        builder.desc("Install prerequisites for upstream TeX Live")
        builder.add_packages(texlive.APT_PREREQS)
        builder.space()

        builder.desc(f"Install TeX Live ({texlive.describe(tl)})")
        builder.run_multiple(texlive.install_commands(tl))
        builder.env("PATH", f"{texlive.BIN_DIR}:${{PATH}}")
        builder.space()

        builder.desc("Install tools and profile packages")
        builder.add_packages(_TOOL_PACKAGES + profile.docker_packages())
        builder.space()
    else:
        # Base + profile packages in one layer so the cache is shared across
        # all paperkit projects regardless of their per-project extra_packages.
        builder.desc("Install TeX Live and dependencies")
        builder.add_packages(_DISTRO_TEX_PACKAGES + _TOOL_PACKAGES + profile.docker_packages())
        builder.space()

    # Pre-seed debconf answers (e.g. EULA acceptance) before installing
    # project extras. Must run before add_packages so the postinst scripts
    # see the preseeded values.
    if config.debconf_selections:
        builder.desc("Pre-seed debconf selections")
        joined = " && ".join(
            f"echo {shlex.quote(s)} | debconf-set-selections" for s in config.debconf_selections
        )
        builder.run(joined)
        builder.space()

    # Project-specific extras in a separate layer: only this layer is rebuilt
    # when extra_packages changes between projects.
    if config.extra_packages:
        builder.desc("Install project-specific extra packages")
        builder.add_packages(config.extra_packages)
        builder.space()

    # After everything a sibling project shares, so the TeX Live layers stay
    # common to projects with and without plots.
    if config.plots is not None:
        _plots_layers(builder, config)

    # bibtex-tidy
    if config.checks.bibtex_tidy.enabled:
        version = config.checks.bibtex_tidy.version
        builder.desc("Install bibtex-tidy for bib file linting")
        builder.run(f"npm install -g bibtex-tidy@{version}")
        builder.space()

    # Copy and install paperkit into the image
    builder.desc("Install paperkit CLI")
    if _is_source_checkout():
        for name in _PAPERKIT_SRC_FILES:
            builder.copy(source=_PAPERKIT_SRC_ROOT / name, destination=CONTAINER_PAPERKIT / name)
        builder.run(f"pip install --break-system-packages {CONTAINER_PAPERKIT}")
    elif _is_index_install():
        # A release: the same version from the index is the same code.
        builder.run(f"pip install --break-system-packages paperkit=={__version__}")
    else:
        # Installed from a git URL, a directory or a file: possibly unreleased
        # code under the last release's number, so the version says nothing.
        # The image gets the installed package itself, the code this process
        # is running.
        builder.copy(
            source=Path(__file__).resolve().parent,
            destination=CONTAINER_PAPERKIT / "src" / "paperkit",
        )
        builder.run(
            # One line in the Dockerfile: printf turns the escapes back into
            # the file's newlines.
            f"printf '%b' {shlex.quote(_installed_pyproject().replace(chr(10), '\\n'))}"
            f" > {CONTAINER_PAPERKIT}/pyproject.toml"
            f" && pip install --break-system-packages {CONTAINER_PAPERKIT}"
        )
    builder.space()

    # Last, after every RUN: those run as root, and a directory root creates
    # under the home (a cache, a config) would not be writable by the user.
    builder.desc("A home directory any user id can write, the same on every host")
    builder.run(f"mkdir -p {CONTAINER_HOME} && chmod 1777 {CONTAINER_HOME}")
    builder.env("HOME", str(CONTAINER_HOME))
    builder.space()

    builder.desc("Set working directory")
    builder.workdir(CONTAINER_WORKDIR)
    return builder


def container_volumes(config: PaperkitConfig) -> dict[str, str]:
    """The project at the working directory, plus a Typst project's local packages.

    The local packages tree is mounted read-only where typst looks for
    package namespaces, so a template kept outside Universe resolves without
    being copied into the image.
    """
    volumes = {str(config.root): str(CONTAINER_WORKDIR)}
    if config.is_typst and config.typst.packages_dir:
        host = Path(config.typst.packages_dir).expanduser().resolve()
        if host.is_dir():
            volumes[str(host)] = f"{typst.PACKAGE_PATH}:ro"
        else:
            print(f"  warning: [typst] packages_dir {host} is not a directory; not mounted")
    return volumes


def run_in_docker(
    config: PaperkitConfig,
    command: str,
    interactive: bool = False,
    verbose: bool = False,
    env: dict[str, str] | None = None,
) -> int:
    """Run a command inside the Docker container. Returns exit code.

    *env* is passed with `docker run --env`. The build timestamp travels this
    way: the image has no git, so the host resolves it and the inner paperkit
    picks it up from the environment.
    """
    runner = ConcreteDockerRunner(
        image=config.image_name,
        name=f"{config.image_name}-run",
        volumes=container_volumes(config),
        environment_variables=env or {},
        other_options=[f"--platform={config.platform}"] if config.platform else [],
        workdir=CONTAINER_WORKDIR,
        tty=True,
        interactive=interactive,
    )

    # Only suppress stdout ([SHELL] lines); keep stderr so the container's
    # actual output (build progress, checks) is visible to the user.
    try:
        with _quiet_stdout(verbose):
            runner.run(commands=[command])
    except subprocess.CalledProcessError as e:
        return e.returncode
    return 0
