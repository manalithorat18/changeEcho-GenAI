"""Changed-line coverage signal shared by the dashboard and the benchmark.

A test is highly relevant to a change when, in a previous run, it *executed the lines the
diff touches*. That is much more specific than "the test called the changed function".

Which line numbers to compare depends on where the coverage was recorded:
  * coverage from the **baseline** tree -> ``side="old"`` (numbers of removed/replaced lines;
    for a pure insertion, the old lines just before and after the insertion point),
  * coverage from the **modified** tree -> ``side="new"`` (numbers of added/replaced lines).
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Set

LineRanges = List[List[int]]                      # [[first, last], ...] inclusive


def changed_lines_from_diff(diff: str, side: str = "new") -> Dict[str, Set[int]]:
    """Map file -> changed line numbers on the requested side of a unified diff."""
    if side not in ("old", "new"):
        raise ValueError("side must be 'old' or 'new'")
    out: Dict[str, Set[int]] = {}
    current = None
    old_ln = new_ln = 0
    block_has_deletion = False      # inside a run of +/- lines that already removed something

    def mark(*nums: int) -> None:
        if current:
            out.setdefault(current, set()).update(n for n in nums if n > 0)

    for line in diff.splitlines():
        if line.startswith("diff --git"):
            current = line.split(" ")[-1].removeprefix("b/")
        elif line.startswith("+++ "):
            path = line[4:].strip()
            if path != "/dev/null":
                current = path.removeprefix("b/")
        elif line.startswith("@@"):
            m = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", line)
            old_ln, new_ln = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
            block_has_deletion = False
        elif current and line.startswith("+") and not line.startswith("+++"):
            if side == "new":
                mark(new_ln)
            elif not block_has_deletion:            # pure insertion: anchor on neighbouring old lines
                mark(old_ln - 1, old_ln)
            new_ln += 1
        elif current and line.startswith("-") and not line.startswith("---"):
            if side == "old":
                mark(old_ln)
            else:                                   # deletion: the line now occupying that spot
                mark(new_ln)
            block_has_deletion = True
            old_ln += 1
        elif current and line.startswith(" "):
            old_ln += 1
            new_ln += 1
            block_has_deletion = False
    return out


def executed(per_file: Dict[str, LineRanges], changed: Dict[str, Set[int]]) -> bool:
    """True if any changed line lies inside an executed range."""
    for fname, wanted in changed.items():
        for a, b in per_file.get(fname, ()):
            if any(a <= ln <= b for ln in wanted):
                return True
    return False


def line_scores(
    lines: Dict[str, Dict[str, LineRanges]],
    changed: Dict[str, Set[int]],
    nodeids: Iterable[str],
    function_trace: Dict[str, float],
    near_miss: float = 0.5,
) -> Dict[str, float]:
    """1.0 if the test executed a changed line; else ``near_miss`` x its function-level score.

    The near-miss branch keeps tests that reached the changed function (or a caller) above tests
    that never came close, without ranking them level with tests that really ran the changed line.
    Tests with no recorded coverage score 0 for this signal.
    """
    out: Dict[str, float] = {}
    for nid in nodeids:
        if executed(lines.get(nid, {}), changed):
            out[nid] = 1.0
        else:
            out[nid] = round(near_miss * function_trace.get(nid, 0.0), 4)
    return out
