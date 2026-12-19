# Copyright (C) 2026 Vrije Universiteit Brussel. All rights reserved.
# SPDX-License-Identifier: MIT
"""Floats the text never refers to.

A figure, table, listing or algorithm that no sentence points at is usually
a leftover, and venues ask that every float be referenced. The floats come
from the build: a caption writes one line to the `.aux` (the entry of the
list of figures, written whether or not that list is printed), and the
labels are there with the number they resolved to. References leave no
trace in the `.aux`, so they are read from the sources the target inputs.

For Typst both halves come from `typst query`, recorded at build time.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from paperkit.checks import CheckResult, CheckStatus, _collect_source_files
from paperkit.config import PaperkitConfig
from paperkit.text_export import _COMMENT_RE, flatten

CHECK_NAME = "Floats"

# What a float is called in the report, by the name its list entry carries.
_KIND_NAMES = {
    "figure": "Figure",
    "table": "Table",
    "listing": "Listing",
    "lstlisting": "Listing",
    "algocf": "Algorithm",
    "algorithm": "Algorithm",
    "raw": "Listing",
    "image": "Figure",
}

_WRITEFILE_RE = re.compile(r"\\@writefile\{(\w+)\}\{\\contentsline\s*")
_NUMBERLINE_RE = re.compile(r"\s*\\numberline\s*\{([^{}]*)\}")
_NEWLABEL_RE = re.compile(r"\\newlabel\{([^{}]+)\}")
_AUX_INPUT_RE = re.compile(r"\\@input\{([^{}]+)\}")
_LABEL_CMD_RE = re.compile(r"\\label\s*\{([^{}]*)\}")
# The letter of a sub-float after its parent's number: 3a, 3(a), 3.a
_SUB_SUFFIX_RE = re.compile(r"[.(]?[a-z][)]?")


@dataclass
class Float:
    kind: str
    number: str
    page: str = ""
    labels: list[str] = field(default_factory=list)
    # Labels of its sub-floats: a reference to one of them reaches the float.
    sub_labels: list[str] = field(default_factory=list)

    @property
    def title(self) -> str:
        name = _KIND_NAMES.get(self.kind, self.kind.capitalize())
        where = f" (page {self.page})" if self.page else ""
        return f"{name} {self.number}{where}"


def _groups(text: str, start: int = 0) -> list[str]:
    """The consecutive top-level `{...}` groups of *text* from *start*."""
    groups: list[str] = []
    i = start
    n = len(text)
    while True:
        while i < n and text[i].isspace():
            i += 1
        if i >= n or text[i] != "{":
            return groups
        depth = 0
        begin = i + 1
        while i < n:
            ch = text[i]
            if ch == "\\":
                i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        if depth != 0:
            return groups
        groups.append(text[begin:i])
        i += 1


def _aux_lines(aux: Path, seen: set[Path]) -> list[str]:
    """The lines of *aux*, with the files it inputs (one per \\include) in place."""
    path = aux.resolve()
    if path in seen or not path.is_file():
        return []
    seen.add(path)
    lines: list[str] = []
    for line in path.read_text(errors="replace").splitlines():
        m = _AUX_INPUT_RE.match(line)
        if m:
            lines += _aux_lines(aux.parent / m.group(1), seen)
        else:
            lines.append(line)
    return lines


def _anchor_kind(anchor: str) -> str:
    """`figure.caption.8` -> `figure`: what hyperref says the label sits in."""
    return anchor.split(".", 1)[0]


def parse_aux_floats(aux: Path) -> list[Float]:
    """The captioned floats of a LaTeX build, each with the labels naming it.

    A label belongs to a float when it carries the float's number and follows
    the float's list entry before any other entry: that is the order a
    `\\caption` then `\\label` pair writes. The anchor hyperref records cannot
    decide it alone (a listing captioned inside a figure gets a `figure`
    anchor), but it does rule out an equation or a section that happens to
    share the number. A label numbered like a sub-float (`3a` for float 3)
    goes to a float with that number: of the kind its anchor names when it
    names one (`subfigure.3.1`), on its page when there is one, else the
    nearest, the one that follows first since parts come before the caption
    of the whole.
    """
    lines = _aux_lines(aux, set())

    floats: list[Float] = []
    float_at: dict[int, Float] = {}
    # (line, key, number, page, anchor) for every label of the document
    labels: list[tuple[int, str, str, str, str]] = []
    # For each label line, the float whose list entry it directly follows.
    current: Float | None = None
    owner: dict[int, Float | None] = {}

    for idx, line in enumerate(lines):
        m = _WRITEFILE_RE.match(line)
        if m:
            current = None
            if m.group(1) == "toc":
                continue
            entry = _groups(line, m.end())
            if len(entry) < 3:
                continue
            kind, heading, page = entry[0].strip(), entry[1], entry[2].strip()
            num = _NUMBERLINE_RE.match(heading)
            if num is None or kind.startswith("sub"):
                continue
            current = Float(kind, num.group(1).strip(), page)
            floats.append(current)
            float_at[idx] = current
            continue
        m = _NEWLABEL_RE.match(line)
        if m:
            key = m.group(1)
            outer = _groups(line, m.end())
            fields = _groups(outer[0]) if outer else []
            if not fields or key.startswith("sub@"):
                continue
            anchor = fields[3].strip() if len(fields) > 3 else ""
            page = fields[1].strip() if len(fields) > 1 else ""
            labels.append((idx, key, fields[0].strip(), page, anchor))
            owner[idx] = current

    kinds = {f.kind for f in floats}

    def may_be_float(anchor: str) -> bool:
        kind = _anchor_kind(anchor)
        return not anchor or kind in kinds or kind.removeprefix("sub") in kinds

    for idx, key, number, page, anchor in labels:
        if not may_be_float(anchor):
            continue
        direct = owner[idx]
        if direct is not None and direct.number == number:
            direct.labels.append(key)
            continue
        parent_kind = _anchor_kind(anchor).removeprefix("sub")
        named = anchor.startswith("sub") and parent_kind in kinds
        parents = [
            ((f.page != page, abs(at - idx), at < idx), f)
            for at, f in float_at.items()
            if number.startswith(f.number)
            and _SUB_SUFFIX_RE.fullmatch(number[len(f.number) :]) is not None
            and (not named or f.kind == parent_kind)
        ]
        if parents:
            min(parents, key=lambda p: p[0])[1].sub_labels.append(key)
    return floats


def _query_text(value: Any) -> str:
    """Plain text of a queried Typst content value, as far as it is plain."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        if isinstance(value.get("text"), str):
            return str(value["text"])
        for key in ("body", "child", "children"):
            if key in value:
                return _query_text(value[key])
    if isinstance(value, list):
        return "".join(_query_text(v) for v in value)
    return ""


def typst_figures(queried: list[dict[str, Any]]) -> list[dict[str, str]]:
    """What the check needs of `typst query <main> figure`, for the build record.

    Only numbered figures with a caption count: a figure without caption is
    Typst's way of centering an image, and nothing can refer to it by number.
    Numbers are counted per kind, in document order, as Typst does.
    """
    counts: dict[str, int] = {}
    figures: list[dict[str, str]] = []
    for fig in queried:
        if not isinstance(fig, dict) or fig.get("numbering") is None or fig.get("caption") is None:
            continue
        kind = fig.get("kind")
        kind = kind if isinstance(kind, str) else "figure"
        counts[kind] = counts.get(kind, 0) + 1
        figures.append(
            {
                "kind": kind,
                "name": _query_text(fig.get("supplement")),
                "number": str(counts[kind]),
                "label": str(fig.get("label") or "").strip("<>"),
            }
        )
    return figures


def source_text(config: PaperkitConfig, main: str, keys: set[str]) -> tuple[str, set[str]]:
    """The text to search for references, and the *keys* whose `\\label` it holds.

    The main file with everything it inputs comes first. When a label of a
    float is not defined there, an input could not be followed (a path built
    by a macro, `\\subfile`, `\\import`), so the project's other sources are
    added. A key defined nowhere is built by a macro: it cannot be searched
    for, and the caller must not call its float unreferenced.
    """
    text = flatten(config.main_file(main))
    defined = set(_LABEL_CMD_RE.findall(text)) & keys
    if defined != keys:
        extra: list[str] = []
        for path in _collect_source_files(config):
            raw = path.read_text(errors="replace")
            extra.append("\n".join(_COMMENT_RE.sub("", line) for line in raw.splitlines()))
        text = "\n".join([text, *extra])
        defined = set(_LABEL_CMD_RE.findall(text)) & keys
    return text, defined


def referenced_keys(text: str, keys: set[str]) -> set[str]:
    """The *keys* that *text* uses as an argument outside their own `\\label`.

    Any command counts (`\\ref`, `\\cref{a,b}`, `\\hyperref[key]`, a project's
    own `\\figref`), so no list of reference commands has to be kept.
    """
    if not keys:
        return set()
    body = _LABEL_CMD_RE.sub("", text)
    alternatives = "|".join(re.escape(k) for k in sorted(keys, key=len, reverse=True))
    pattern = re.compile(r"[{\[,]\s*(" + alternatives + r")\s*(?=[}\],])")
    return set(pattern.findall(body))


def referenced_ranges(text: str, keys: set[str]) -> list[tuple[str, str]]:
    """Pairs of *keys* the text names as the two ends of a range.

    "Figures 3 to 9" refers to the seven of them while naming two:
    `\\ref{a} to~\\ref{b}`, `\\ref{a}--\\ref{b}`, `\\crefrange{a}{b}`.
    """
    if not keys:
        return []
    alternatives = "|".join(re.escape(k) for k in sorted(keys, key=len, reverse=True))
    key = r"\{\s*(" + alternatives + r")\s*\}"
    spaced = r"(?:\s|~|\\,|\\ )*"
    joined = re.compile(
        key
        + spaced
        + r"(?:--?-?|\\textendash\b|to\b|through\b)"
        + spaced
        + r"\\[A-Za-z]+\*?\s*"
        + key
    )
    command = re.compile(r"refrange\*?\s*" + key + r"\s*" + key)
    body = _LABEL_CMD_RE.sub("", text)
    return joined.findall(body) + command.findall(body)


def _in_ranges(floats: list[Float], ranges: list[tuple[str, str]]) -> set[int]:
    """Positions in *floats* of those lying between the two ends of a range."""
    where = {k: i for i, f in enumerate(floats) for k in f.labels + f.sub_labels}
    covered: set[int] = set()
    for first, last in ranges:
        lo, hi = sorted((where[first], where[last]))
        if floats[lo].kind == floats[hi].kind:
            covered |= {i for i in range(lo, hi + 1) if floats[i].kind == floats[lo].kind}
    return covered


def _result(
    floats: list[Float],
    used: set[str],
    searchable: set[str],
    ignore: set[str],
    unlabelled: bool,
    label_hint: str,
    in_range: set[int] | None = None,
) -> CheckResult:
    messages: list[str] = []
    notes: list[str] = []
    for i, f in enumerate(floats):
        own = f.labels + f.sub_labels
        if set(own) & (used | ignore) or i in (in_range or ()):
            continue
        if not f.labels:
            if unlabelled and not f.sub_labels:
                messages.append(f"{f.title} has no label{label_hint}")
            elif f.sub_labels:
                messages.append(f"{f.title} is never referenced: {', '.join(f.sub_labels)}")
            continue
        if not set(own) & searchable:
            notes.append(f"{f.title} not checked, its label is built by a macro: {f.labels[0]}")
            continue
        messages.append(f"{f.title} is never referenced: {', '.join(f.labels)}")
    if messages:
        return CheckResult(CHECK_NAME, CheckStatus.WARNING, messages + notes)
    summary = f"{len(floats)} float(s), all referenced" if floats else "No floats"
    return CheckResult(CHECK_NAME, CheckStatus.CLEAN, [summary, *notes], show_details=bool(notes))


def check_latex(config: PaperkitConfig, main: str, aux: Path | None) -> CheckResult:
    if aux is None or not aux.is_file():
        return CheckResult(
            CHECK_NAME, CheckStatus.SKIPPED, ["no .aux file to read the floats from"]
        )
    floats = parse_aux_floats(aux)
    keys = {k for f in floats for k in f.labels + f.sub_labels}
    text, defined = source_text(config, main, keys)
    cfg = config.checks.unreferenced_floats
    return _result(
        floats,
        referenced_keys(text, keys),
        defined,
        set(cfg.ignore),
        cfg.unlabelled,
        " (put a \\label after its \\caption)",
        _in_ranges(floats, referenced_ranges(text, keys)),
    )


def check_typst(config: PaperkitConfig, cites: Path | None) -> CheckResult:
    if cites is None or not cites.is_file():
        return CheckResult(CHECK_NAME, CheckStatus.SKIPPED, ["no record of the figures"])
    data = json.loads(cites.read_text())
    if "figures" not in data:
        # A record written by an earlier paperkit, or the query failed.
        return CheckResult(
            CHECK_NAME,
            CheckStatus.CLEAN,
            ["not checked: build again to record the figures"],
            show_details=True,
        )
    floats: list[Float] = []
    for fig in data["figures"]:
        f = Float(fig["kind"], fig["number"], labels=[fig["label"]] if fig["label"] else [])
        if fig.get("name"):
            f.kind = fig["name"]
        floats.append(f)
    keys = {k for f in floats for k in f.labels}
    cfg = config.checks.unreferenced_floats
    used = set(data.get("citations", [])) & keys
    return _result(floats, used, keys, set(cfg.ignore), cfg.unlabelled, "")


def check_floats(
    config: PaperkitConfig, main: str, aux: Path | None, cites: Path | None
) -> CheckResult:
    """Warn about floats of *main* that its text never refers to."""
    if config.is_typst:
        return check_typst(config, cites)
    return check_latex(config, main, aux)
