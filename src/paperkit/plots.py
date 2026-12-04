# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT

"""Deterministic plot generation: `paperkit plot` and the Plots check.

A paper declares, under [plots], the exact interpreter, a requirements file
of exact pins and the script runs that produce its figures. Two machines
then regenerate the same bytes, because nothing about the run is left to
the machine: the CPython comes from a pinned uv, the packages are exactly
the pinned ones (installed without resolving dependencies, then checked for
completeness), and the scripts run with a fixed timestamp, hash seed and
time zone.

The scripts never write into the working tree. They run in a shadow of it,
a temporary directory where the directories holding declared outputs are
real and everything else is a link to the original. A check compares what
they produced with the committed files; a normal run copies back only the
files whose bytes changed, and only if every entry succeeded.
"""

import fnmatch
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from paperkit import reproducible, trace

if TYPE_CHECKING:
    from paperkit.config import PaperkitConfig

# The uv release verified for this paperkit: it installs the declared CPython
# and the packages in the image. Bump per release, with both checksums.
KNOWN_GOOD_UV = "0.11.19"
KNOWN_GOOD_UV_SHA256 = {
    "x86_64": "7035608168e106375b36d0c818d537a889c51a8625fe7f8f7cad5e62b947c368",
    "aarch64": "83b13ab184a45b7d9a3b0e4b10eaebd50ad41e66cb16dcce8e60aa7be13ae399",
}
UV_RELEASES = "https://github.com/astral-sh/uv/releases/download"

# Where the environment lives in the image. The inner paperkit learns about
# it from VENV_VAR, which only the image sets.
IMAGE_DIR = "/opt/paperkit-plots"
IMAGE_VENV = f"{IMAGE_DIR}/venv"
IMAGE_PYTHONS = f"{IMAGE_DIR}/python"
IMAGE_REQUIREMENTS = f"{IMAGE_DIR}/requirements.txt"
VENV_VAR = "PAPERKIT_PLOTS_VENV"
STAMP = "paperkit-plots.json"
# Regenerated files a check found different, kept for a side-by-side look.
CHECK_DIR = "plots-check"

_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_VERSION_RE = re.compile(r"\d+\.\d+\.\d+")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
# name==version, with optional extras and an optional environment marker.
_PIN_RE = re.compile(
    r"(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)(\[[A-Za-z0-9._,\s-]+\])?"
    r"\s*==\s*(?P<version>[A-Za-z0-9][A-Za-z0-9.!+_-]*)(\s*;.*)?"
)
_HASH_RE = re.compile(r"--hash[= ]sha256:[0-9a-f]{64}")


class PlotsError(Exception):
    """Something that stops a plot run before or outside the scripts."""


@dataclass
class PlotEntry:
    name: str
    # The script, relative to the project root, run by the declared interpreter.
    script: str = ""
    args: list[str] = field(default_factory=list)
    # Files the run must produce, relative to the root; what a check compares.
    outputs: list[str] = field(default_factory=list)
    # Extra environment for this run, on top of the fixed one.
    env: dict[str, str] = field(default_factory=dict)


@dataclass
class PlotsConfig:
    # Exact CPython, "X.Y.Z", installed by uv; never the machine's own.
    python: str = ""
    # Requirements file of exact pins (name==version), relative to the root.
    requirements: str = ""
    # uv release installed in the image, and its tarball checksum when it is
    # not the release this paperkit knows.
    uv: str = KNOWN_GOOD_UV
    uv_sha256: str | None = None
    # Committed files next to the outputs that no entry is expected to
    # produce: glob patterns on root-relative paths.
    ignore: list[str] = field(default_factory=list)
    entries: list[PlotEntry] = field(default_factory=list)


@dataclass(frozen=True)
class Pins:
    names: list[str]
    hashed: bool


# --------------------------------------------------------------- configuration


def _relative(section: str, key: str, value: object) -> str:
    """A path inside the project: relative, and never climbing out of it."""
    if not isinstance(value, str) or not value:
        raise ValueError(f"{section} {key}: expected a non-empty path")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"{section} {key}: {value!r} must be relative to the project root")
    return path.as_posix()


def _strings(section: str, key: str, value: object) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise ValueError(f"{section} {key}: expected a list of strings")
    return list(value)


def parse_entry(raw: object, index: int) -> PlotEntry:
    where = f"[[plots.entry]] #{index}"
    if not isinstance(raw, dict):
        raise ValueError(f"{where}: expected a table")
    known = set(PlotEntry.__dataclass_fields__)
    unknown = sorted(set(raw) - known)
    if unknown:
        raise ValueError(
            f"{where}: unknown key(s): {', '.join(unknown)} (expected: {', '.join(sorted(known))})",
        )
    name = raw.get("name")
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        raise ValueError(f"{where} name: expected letters, digits, '.', '_' or '-'")
    where = f"[[plots.entry]] {name!r}"
    entry = PlotEntry(name=name)
    entry.script = _relative(where, "script", raw.get("script"))
    if "args" in raw:
        entry.args = _strings(where, "args", raw["args"])
    outputs = _strings(where, "outputs", raw.get("outputs"))
    if not outputs:
        raise ValueError(f"{where} outputs: name at least one file the script produces")
    entry.outputs = [_relative(where, "outputs", o) for o in outputs]
    if "env" in raw:
        env = raw["env"]
        if not isinstance(env, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in env.items()
        ):
            raise ValueError(f"{where} env: expected a table of strings")
        entry.env = dict(env)
    return entry


def parse_plots(raw: dict[str, object]) -> PlotsConfig:
    """Build a PlotsConfig from the [plots] table, rejecting bad values early."""
    pc = PlotsConfig()
    known = (set(PlotsConfig.__dataclass_fields__) - {"entries"}) | {"entry"}
    unknown = sorted(set(raw) - known)
    if unknown:
        raise ValueError(
            f"[plots] unknown key(s): {', '.join(unknown)} (expected: {', '.join(sorted(known))})",
        )
    python = raw.get("python")
    if not isinstance(python, str) or not _VERSION_RE.fullmatch(python):
        raise ValueError(
            '[plots] python: expected an exact version "X.Y.Z"; '
            "a range would let two machines pick different interpreters",
        )
    pc.python = python
    pc.requirements = _relative("[plots]", "requirements", raw.get("requirements"))
    if "uv" in raw:
        uv = raw["uv"]
        if not isinstance(uv, str) or not _VERSION_RE.fullmatch(uv):
            raise ValueError(f'[plots] uv: expected "X.Y.Z", got {uv!r}')
        pc.uv = uv
    if "uv_sha256" in raw:
        digest = raw["uv_sha256"]
        if not isinstance(digest, str) or not _SHA256_RE.fullmatch(digest):
            raise ValueError("[plots] uv_sha256: expected 64 hex characters")
        pc.uv_sha256 = digest
    if "ignore" in raw:
        pc.ignore = _strings("[plots]", "ignore", raw["ignore"])
    entries = raw.get("entry", [])
    if not isinstance(entries, list):
        raise ValueError("[plots] entry: expected [[plots.entry]] tables")
    pc.entries = [parse_entry(e, i) for i, e in enumerate(entries, start=1)]

    names: set[str] = set()
    owners: dict[str, str] = {}
    for entry in pc.entries:
        if entry.name in names:
            raise ValueError(f"[[plots.entry]] name {entry.name!r} is used twice")
        names.add(entry.name)
        for output in entry.outputs:
            if output in owners:
                raise ValueError(
                    f"[[plots.entry]] {output} is an output of both "
                    f"{owners[output]!r} and {entry.name!r}",
                )
            owners[output] = entry.name
    return pc


def read_pins(path: Path) -> Pins:
    """The packages a requirements file pins; anything but an exact pin is refused.

    A range, a URL or an include would let the installed set depend on the
    day or the machine, which is the one thing this file exists to prevent.
    """
    if not path.is_file():
        raise PlotsError(f"[plots] requirements: {path} not found")
    names: list[str] = []
    hashed: list[bool] = []
    logical = ""
    for number, raw_line in enumerate(path.read_text().splitlines(), start=1):
        line = raw_line.split(" #")[0].strip() if not raw_line.lstrip().startswith("#") else ""
        if line.endswith("\\"):
            logical += line[:-1] + " "
            continue
        logical = (logical + line).strip()
        if not logical:
            continue
        requirement = _HASH_RE.sub("", logical).strip()
        m = _PIN_RE.fullmatch(requirement)
        if not m:
            raise PlotsError(
                f"{path.name}:{number}: {requirement!r} is not an exact pin; "
                "every line must be name==version (hashes allowed)",
            )
        names.append(m["name"])
        hashed.append(bool(_HASH_RE.search(logical)))
        logical = ""
    if not names:
        raise PlotsError(f"{path.name}: no package is pinned")
    if any(hashed) and not all(hashed):
        missing = ", ".join(n for n, h in zip(names, hashed, strict=True) if not h)
        raise PlotsError(f"{path.name}: some pins carry hashes and some do not ({missing})")
    return Pins(names, all(hashed))


def env_key(pc: PlotsConfig, root: Path) -> str:
    """What identifies an environment: the interpreter and the requirements, byte for byte."""
    digest = hashlib.sha256()
    digest.update(pc.python.encode())
    digest.update(b"\0")
    digest.update((root / pc.requirements).read_bytes())
    return digest.hexdigest()


# ----------------------------------------------------------------- environment


def uv_url(version: str, arch: str) -> str:
    return f"{UV_RELEASES}/{version}/uv-{arch}-unknown-linux-gnu.tar.gz"


def expected_uv_sha256(pc: PlotsConfig, arch: str) -> str:
    if pc.uv_sha256:
        return pc.uv_sha256
    known = KNOWN_GOOD_UV_SHA256.get(arch) if pc.uv == KNOWN_GOOD_UV else None
    if not known:
        raise ValueError(
            f"[plots] uv_sha256: no known checksum for uv {pc.uv} on {arch}; "
            f"set it (sha256 of {uv_url(pc.uv, arch)})",
        )
    return known


def _install_steps(uv: str, python: str, venv: str, requirements: str, hashed: bool) -> list[str]:
    """The uv calls that make the environment, the same in the image and on a host."""
    py = shlex.quote(f"{venv}/bin/python")
    return [
        f"{uv} python install {python}",
        # only-managed: the CPython uv downloads, whatever the machine has.
        f"{uv} venv --python {python} --python-preference only-managed {shlex.quote(venv)}",
        # --no-deps: exactly the pinned packages, nothing resolved on the day.
        f"{uv} pip install --python {py} --no-deps"
        f"{' --require-hashes' if hashed else ''} -r {shlex.quote(requirements)}",
        # ... and a dependency nobody pinned is then an error, not a download.
        f"{uv} pip check --python {py}",
    ]


def image_commands(pc: PlotsConfig, root: Path, arch: str) -> list[str]:
    """Shell steps that bake uv, the CPython and the packages into the image."""
    pins = read_pins(root / pc.requirements)
    url = uv_url(pc.uv, arch)
    digest = expected_uv_sha256(pc, arch)
    stamp = json.dumps({"key": env_key(pc, root), "python": pc.python, "uv": pc.uv})
    return [
        f"curl -fsSL -o /tmp/uv.tar.gz {shlex.quote(url)}",
        f'echo "{digest}  /tmp/uv.tar.gz" | sha256sum -c -',
        "tar -xzf /tmp/uv.tar.gz -C /tmp",
        f"install -m 0755 /tmp/uv-{arch}-unknown-linux-gnu/uv /usr/local/bin/uv",
        "rm -rf /tmp/uv.tar.gz /tmp/uv-*",
        *_install_steps("uv --no-cache", pc.python, IMAGE_VENV, IMAGE_REQUIREMENTS, pins.hashed),
        f"printf '%s' {shlex.quote(stamp)} > {IMAGE_VENV}/{STAMP}",
        f"chmod -R a+rX {IMAGE_DIR}",
    ]


def host_cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "paperkit" / "plots"


def _stamp_key(venv: Path) -> str | None:
    try:
        return str(json.loads((venv / STAMP).read_text())["key"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _host_venv(pc: PlotsConfig, root: Path, create: bool) -> Path | None:
    """The venv for these pins on this machine, made with uv if allowed."""
    key = env_key(pc, root)
    venv = host_cache_dir() / key[:16]
    if _stamp_key(venv) == key:
        return venv
    if not create:
        return None
    uv = shutil.which("uv")
    if uv is None:
        raise PlotsError(
            "uv is not installed, and paperkit will not fall back to another Python: "
            f"install uv (https://docs.astral.sh/uv/) to get CPython {pc.python} with the "
            "pinned packages, or run without --no-docker",
        )
    pins = read_pins(root / pc.requirements)
    shutil.rmtree(venv, ignore_errors=True)  # an interrupted attempt has no stamp
    venv.parent.mkdir(parents=True, exist_ok=True)
    steps = _install_steps(
        shlex.quote(uv), pc.python, str(venv), str(root / pc.requirements), pins.hashed
    )
    for step in steps:
        trace.command(shlex.split(step))
        proc = subprocess.run(shlex.split(step), capture_output=True, text=True)
        if proc.returncode != 0:
            shutil.rmtree(venv, ignore_errors=True)
            tail = "\n".join((proc.stderr or proc.stdout).strip().splitlines()[-12:])
            raise PlotsError(f"could not prepare the plot environment:\n$ {step}\n{tail}")
    (venv / STAMP).write_text(json.dumps({"key": key, "python": pc.python}))
    return venv


def find_python(config: "PaperkitConfig", create: bool = True) -> Path | None:
    """The interpreter of the declared environment, or None when *create* is
    off and no environment exists yet. Never another Python."""
    pc = config.plots
    if pc is None:
        raise PlotsError("no [plots] section in .paperkit.toml")
    baked = os.environ.get(VENV_VAR)
    if baked:
        venv: Path | None = Path(baked)
        if _stamp_key(Path(baked)) != env_key(pc, config.root):
            raise PlotsError(
                "the image's plot environment does not match [plots] "
                "(interpreter or requirements changed); rebuild the image",
            )
    else:
        venv = _host_venv(pc, config.root, create)
    if venv is None:
        return None
    python = venv / "bin" / "python"
    proc = subprocess.run(
        [str(python), "-c", "import platform; print(platform.python_version())"],
        capture_output=True,
        text=True,
    )
    version = proc.stdout.strip()
    if proc.returncode != 0 or version != pc.python:
        raise PlotsError(
            f"{python} is Python {version or '?'}, not the declared {pc.python}; refusing to run",
        )
    return python


# ------------------------------------------------------------------------ run


@dataclass
class OutputState:
    path: str  # relative to the root
    # identical | differs | new (nothing committed) | missing (not produced)
    status: str
    sha256: str | None = None
    committed_sha256: str | None = None


@dataclass
class EntryRun:
    entry: PlotEntry
    returncode: int
    output: str
    files: list[OutputState] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and all(f.status != "missing" for f in self.files)


@dataclass
class PlotRun:
    entries: list[EntryRun]
    # Files a script wrote next to its outputs without declaring them.
    undeclared: list[str] = field(default_factory=list)
    # Committed files next to the outputs that no entry produces.
    leftovers: list[str] = field(default_factory=list)
    # Outputs no source file mentions.
    unused: list[str] = field(default_factory=list)
    # Paths written to the working tree (a normal run that succeeded).
    written: list[str] = field(default_factory=list)
    # Where a check kept the files that differ.
    kept: Path | None = None

    @property
    def ok(self) -> bool:
        return all(e.ok for e in self.entries)

    @property
    def files(self) -> list[OutputState]:
        return [f for e in self.entries for f in e.files]

    @property
    def changed(self) -> list[OutputState]:
        return [f for f in self.files if f.status in ("differs", "new")]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def all_outputs(pc: PlotsConfig) -> set[str]:
    return {o for e in pc.entries for o in e.outputs}


def _output_dirs(pc: PlotsConfig) -> set[PurePosixPath]:
    return {PurePosixPath(o).parent for o in all_outputs(pc)}


def make_shadow(root: Path, scratch: Path, pc: PlotsConfig, skip: set[str]) -> None:
    """Mirror *root* in *scratch* so scripts can write outputs without touching it.

    Directories on the way to a declared output are real; the files in the
    ones that hold outputs are copies, minus the outputs themselves, so a
    script finds what it expects there and cannot overwrite a committed
    file. Everything else is a link to the original, which keeps this cheap
    whatever the repository holds.
    """
    outputs = {PurePosixPath(o) for o in all_outputs(pc)}
    holders = _output_dirs(pc)
    real = {PurePosixPath(".")}
    for holder in holders:
        real.add(holder)
        real.update(holder.parents)

    def populate(rel: PurePosixPath) -> None:
        here = root / rel
        (scratch / rel).mkdir(parents=True, exist_ok=True)
        if not here.is_dir():
            return
        for child in sorted(here.iterdir()):
            child_rel = rel / child.name
            if rel == PurePosixPath(".") and child.name in skip:
                continue
            target = scratch / child_rel
            if child.is_dir() and not child.is_symlink() and child_rel in real:
                populate(child_rel)
            elif child_rel in outputs:
                continue
            elif rel in holders and child.is_file():
                shutil.copy2(child, target)
            else:
                target.symlink_to(child)

    populate(PurePosixPath("."))
    for directory in real:  # an output directory that does not exist yet
        (scratch / directory).mkdir(parents=True, exist_ok=True)


def run_environment(source_date: reproducible.SourceDate, scratch_tmp: Path) -> dict[str, str]:
    """What every script runs with, on top of the caller's environment."""
    return {
        reproducible.EPOCH_VAR: str(source_date.epoch),
        "PYTHONHASHSEED": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
        "TZ": "UTC",
        "MPLBACKEND": "Agg",
        # matplotlib caches its font list here; a home directory may not
        # exist in a container, and a stale cache is machine state.
        "MPLCONFIGDIR": str(scratch_tmp),
    }


def select(pc: PlotsConfig, names: tuple[str, ...] | list[str]) -> list[PlotEntry]:
    if not names:
        return list(pc.entries)
    by_name = {e.name: e for e in pc.entries}
    unknown = [n for n in names if n not in by_name]
    if unknown:
        known = ", ".join(by_name) or "none"
        raise PlotsError(f"unknown plot entry: {', '.join(unknown)} (known: {known})")
    return [by_name[n] for n in names]


def find_leftovers(root: Path, pc: PlotsConfig) -> list[str]:
    """Files that look like figures, sit next to declared ones, and that no
    entry produces: a figure whose script was dropped, usually."""
    outputs = all_outputs(pc)
    found: list[str] = []
    for holder in sorted(_output_dirs(pc)):
        suffixes = {PurePosixPath(o).suffix for o in outputs if PurePosixPath(o).parent == holder}
        directory = root / holder
        if not directory.is_dir():
            continue
        for child in sorted(directory.iterdir()):
            rel = (holder / child.name).as_posix()
            if not child.is_file() or child.suffix not in suffixes or rel in outputs:
                continue
            if any(fnmatch.fnmatch(rel, pattern) for pattern in pc.ignore):
                continue
            found.append(rel)
    return found


def find_unused(config: "PaperkitConfig", outputs: list[str]) -> list[str]:
    """Outputs whose name appears in no source file of the paper."""
    from paperkit.checks import _collect_source_files

    text = "".join(p.read_text(errors="replace") for p in _collect_source_files(config))
    return [o for o in outputs if PurePosixPath(o).stem not in text]


def run_plots(
    config: "PaperkitConfig",
    python: Path,
    names: tuple[str, ...] | list[str] = (),
    check: bool = False,
) -> PlotRun:
    """Run the selected entries in a shadow tree and compare with the working tree.

    With *check*, nothing in the working tree changes except the kept copies
    of differing files under the build directory. Otherwise the changed
    outputs are copied back, all of them or, if any entry failed, none.
    """
    pc = config.plots
    if pc is None:
        raise PlotsError("no [plots] section in .paperkit.toml")
    root = config.root
    entries = select(pc, names)
    for entry in entries:
        if not (root / entry.script).is_file():
            raise PlotsError(f"[[plots.entry]] {entry.name!r}: script {entry.script} not found")
    source_date = reproducible.resolve(config.source_date_epoch, root)

    scratch = Path(tempfile.mkdtemp(prefix="paperkit-plots-"))
    try:
        tree = scratch / "tree"
        scratch_tmp = scratch / "tmp"
        scratch_tmp.mkdir()
        make_shadow(root, tree, pc, skip={".git", PurePosixPath(config.output_dir).parts[0]})
        holders = sorted(_output_dirs(pc))
        before = {h: {p.name for p in (tree / h).iterdir()} for h in holders}

        fixed_env = run_environment(source_date, scratch_tmp)
        base_env = {**os.environ, **fixed_env}
        runs: list[EntryRun] = []
        for entry in entries:
            # Shown as run from the project root, which is what the shadow
            # tree stands for; its own path is temporary.
            trace.command(
                [str(python), "-B", entry.script, *entry.args],
                {**fixed_env, "MPLCONFIGDIR": "<tmp>", **entry.env},
            )
            proc = subprocess.run(
                [str(python), "-B", entry.script, *entry.args],
                cwd=tree,
                env={**base_env, **entry.env},
                capture_output=True,
                text=True,
                errors="replace",
            )
            run = EntryRun(entry, proc.returncode, (proc.stdout + proc.stderr).strip())
            for output in entry.outputs:
                made, committed = tree / output, root / output
                if not made.is_file():
                    run.files.append(OutputState(output, "missing"))
                    continue
                new = _sha256(made)
                old = _sha256(committed) if committed.is_file() else None
                status = "new" if old is None else "identical" if old == new else "differs"
                run.files.append(OutputState(output, status, new, old))
            runs.append(run)

        result = PlotRun(runs)
        declared = all_outputs(pc)
        for holder in holders:
            for name in sorted({p.name for p in (tree / holder).iterdir()} - before[holder]):
                rel = (holder / name).as_posix()
                if rel not in declared:
                    result.undeclared.append(rel)
        result.leftovers = find_leftovers(root, pc)
        result.unused = find_unused(config, [f.path for f in result.files])

        keep = root / config.output_dir / CHECK_DIR
        if check:
            shutil.rmtree(keep, ignore_errors=True)
            for state in result.changed:
                target = keep / state.path
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(tree / state.path, target)
                result.kept = keep
        elif result.ok:
            for state in result.changed:
                target = root / state.path
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(tree / state.path, target)
                result.written.append(state.path)
        return result
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
