# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""Tests for how the Docker image installs paperkit itself."""

from pathlib import Path

import pytest
from pythainer.builders import render_dockerfile_content

from paperkit import __version__, docker
from paperkit.config import PaperkitConfig, load_config


def _dockerfile() -> str:
    builder = docker.make_builder(PaperkitConfig())
    return render_dockerfile_content(package_manager="apt", commands=builder._build_commands)


def test_source_checkout_copies_only_what_pip_needs() -> None:
    assert docker._is_source_checkout()
    dockerfile = _dockerfile()
    for name in docker._PAPERKIT_SRC_FILES:
        assert f"COPY {name} {docker.CONTAINER_PAPERKIT}/{name}" in dockerfile
    assert f"pip install --break-system-packages {docker.CONTAINER_PAPERKIT}" in dockerfile
    assert "COPY paperkit " not in dockerfile  # never the whole repository


def test_installed_package_installs_same_version_from_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(docker, "_is_source_checkout", lambda: False)
    monkeypatch.setattr(docker, "_is_index_install", lambda: True)
    dockerfile = _dockerfile()
    assert f"pip install --break-system-packages paperkit=={__version__}" in dockerfile
    assert "COPY" not in dockerfile.split("# Install paperkit CLI")[1]


def test_an_install_from_elsewhere_puts_its_own_code_in_the_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Installed from a git URL or a directory: the code may be unreleased and
    # still carry the last release's number, so the image must not take that
    # number to the index. It gets the installed package instead.
    monkeypatch.setattr(docker, "_is_source_checkout", lambda: False)
    monkeypatch.setattr(docker, "_is_index_install", lambda: False)
    install = _dockerfile().split("# Install paperkit CLI")[1]
    assert f"COPY paperkit {docker.CONTAINER_PAPERKIT}/src/paperkit" in install
    assert f"pip install --break-system-packages {docker.CONTAINER_PAPERKIT}" in install
    assert f"paperkit=={__version__}" not in install
    # The generated pyproject travels on one Dockerfile line.
    run = next(line for line in install.splitlines() if "printf" in line)
    assert "[project.scripts]" in run and "pyproject.toml" in run


def test_the_synthesized_pyproject_matches_the_real_one() -> None:
    import tomllib

    made = tomllib.loads(docker._installed_pyproject())
    real = tomllib.loads((docker._PAPERKIT_SRC_ROOT / "pyproject.toml").read_text())
    assert made["project"]["version"] == __version__
    assert made["project"]["dependencies"] == real["project"]["dependencies"]
    assert made["project"]["scripts"] == real["project"]["scripts"]
    assert made["build-system"]["build-backend"] == real["build-system"]["build-backend"]


def test_where_an_install_came_from_is_read_from_its_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Dist:
        def __init__(self, record: str | None) -> None:
            self.record = record

        def read_text(self, name: str) -> str | None:
            assert name == "direct_url.json"
            return self.record

    git = '{"url": "https://example.org/paperkit.git", "vcs_info": {"vcs": "git"}}'
    monkeypatch.setattr(docker.importlib.metadata, "distribution", lambda name: Dist(git))
    assert not docker._is_index_install()
    monkeypatch.setattr(docker.importlib.metadata, "distribution", lambda name: Dist(None))
    assert docker._is_index_install()


_PROJECTS = sorted(
    p.parent
    for root in ("tests/papers", "examples")
    for p in (Path(__file__).resolve().parents[1] / root).glob("*/.paperkit.toml")
)


@pytest.mark.parametrize("project", _PROJECTS, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_the_image_ends_with_a_home_any_user_can_write(project: Path) -> None:
    """The container runs with the host's user id, which the image does not know.

    Docker then sets HOME=/, and LuaLaTeX's font loader quits for want of a
    writable cache. The home is set after the last RUN: those run as root,
    and what root creates under the home the user cannot write.
    """
    lines = docker.render_dockerfile(load_config(project / ".paperkit.toml")).splitlines()
    home = lines.index("ENV HOME=/home/paperkit")
    assert lines[home - 1] == "RUN mkdir -p /home/paperkit && chmod 1777 /home/paperkit"
    assert not [line for line in lines[home:] if line.startswith(("RUN", "USER"))]
    assert len([line for line in lines if line.startswith("ENV HOME")]) == 1
