"""Per-mutant signals available *before* running tests on the mutant.

* dependency : static only - tests are linked to functions through the names they
               call in their own source, then scored with ChangeEcho's call-graph
               distance (``DependencyAnalyzer``).
* trace      : dynamic - function traces recorded on the *baseline* run, scored
               with ChangeEcho's graded formula (1.0 for the changed function,
               1/(1+0.8*d) for d-hop callers).
* semantic   : offline lexical proxy for GenAI reasoning (see ``LexicalSemanticScorer``).
               It never looks at test *names*, unlike the legacy keyword heuristic.
"""
from __future__ import annotations

import ast
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from src.change_analyzer import ChangeAnalyzer
from src.dependency_analyzer import DependencyAnalyzer

_STOP = {
    "self", "cls", "assert", "def", "return", "test", "tests", "true", "false", "none", "import", "from",
    "class", "if", "else", "elif", "for", "in", "not", "and", "or", "is", "with", "as", "pytest", "raises",
    "lambda", "len", "str", "int", "list", "dict", "set", "tuple", "range", "isinstance", "print",
}


def _tokens(text: str) -> List[str]:
    out: List[str] = []
    for raw in re.findall(r"[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?", text):
        if raw[0].isdigit():
            out.append(raw)
            continue
        parts = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", raw).lower().split("_")
        out.extend(p for p in parts if p and p not in _STOP and len(p) > 1)
    return out


@dataclass
class TestInfo:
    nodeid: str
    file: str
    name: str
    source: str
    called: Set[str] = field(default_factory=set)
    tokens: List[str] = field(default_factory=list)


def build_test_index(project_dir: Path, nodeids: Iterable[str]) -> Dict[str, TestInfo]:
    """Parse test files and attach source text / called names to each pytest node id."""
    project_dir = Path(project_dir)
    by_file: Dict[str, Dict[str, ast.AST]] = {}
    index: Dict[str, TestInfo] = {}
    for nid in nodeids:
        file_part, _, rest = nid.partition("::")
        name = rest.split("::")[-1].split("[")[0] if rest else ""
        if file_part not in by_file:
            funcs: Dict[str, ast.AST] = {}
            src_path = project_dir / file_part
            try:
                text = src_path.read_text(encoding="utf-8")
                tree = ast.parse(text)
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        funcs.setdefault(node.name, node)
                by_file[file_part] = {"_text": text, **funcs}  # type: ignore[dict-item]
            except Exception:
                by_file[file_part] = {"_text": ""}  # type: ignore[dict-item]
        entry = by_file[file_part]
        node = entry.get(name)
        info = TestInfo(nid, file_part, name, "")
        if node is not None:
            seg = ast.get_source_segment(entry["_text"], node) or ""  # type: ignore[arg-type]
            info.source = seg
            for n in ast.walk(node):
                if isinstance(n, ast.Call):
                    if isinstance(n.func, ast.Name):
                        info.called.add(n.func.id)
                    elif isinstance(n.func, ast.Attribute):
                        info.called.add(n.func.attr)
            # fixture / helper bodies live outside the test; include module-level text lightly
            info.tokens = _tokens(seg)
        index[nid] = info
    return index


# --------------------------------------------------------------------------
@dataclass
class ChangeContext:
    diff: str
    modified_functions: List[str]          # bare names, as ChangeEcho's ChangeAnalyzer reports
    modified_files: List[str]
    dep_scores: Dict[str, float]           # function -> static score
    affected: Dict[str, int]               # function -> hop distance from modified
    changed_tokens: Counter                # weighted tokens from the diff
    changed_lines: Dict[str, Set[int]] = field(default_factory=dict)       # file -> new-side line numbers
    changed_lines_old: Dict[str, Set[int]] = field(default_factory=dict)   # file -> old-side line numbers


def analyze_change(project_dir: Path, diff: str, dep: DependencyAnalyzer) -> ChangeContext:
    res = ChangeAnalyzer(repo_root=str(project_dir)).parse_diff(diff)
    mods = list(dict.fromkeys(f.function_name for f in res.modified_functions))
    impact = dep.compute_impact(mods)
    weights: Counter = Counter()
    for line in diff.splitlines():
        if line.startswith(("+++", "---", "diff ", "@@")):
            continue
        if line.startswith(("+", "-")):
            for t in _tokens(line[1:]):
                weights[t] += 1.0
        elif line.startswith(" "):
            for t in _tokens(line[1:]):
                weights[t] += 0.25
    for m in mods:
        for t in _tokens(m):
            weights[t] += 2.0
    return ChangeContext(diff, mods, res.modified_files, impact.dependency_scores, impact.affected_functions,
                         weights, changed_lines_from_diff(diff, "new"), changed_lines_from_diff(diff, "old"))


from src.coverage_signal import changed_lines_from_diff, line_scores as _core_line_scores  # noqa: E402


# --------------------------------------------------------------------------
def dependency_scores(tests: Dict[str, TestInfo], ctx: ChangeContext) -> Dict[str, float]:
    """Static: best call-graph score among names the test source calls."""
    out: Dict[str, float] = {}
    for nid, info in tests.items():
        out[nid] = max((ctx.dep_scores.get(name, 0.0) for name in info.called), default=0.0)
    return out


def trace_scores(
    traces: Dict[str, List[str]],
    ctx: ChangeContext,
    nodeids: Iterable[str],
) -> Dict[str, float]:
    """Dynamic: graded closeness between the test's executed functions and the change."""
    mods = set(ctx.modified_functions)
    out: Dict[str, float] = {}
    for nid in nodeids:
        best = 0.0
        for entry in traces.get(nid, []):
            _, _, qual = entry.partition("::")
            bare = qual.split(".")[-1].split("<locals>.")[-1]
            if bare in mods:
                best = 1.0
                break
            d = ctx.affected.get(bare)
            if d is not None:
                best = max(best, round(1.0 / (1.0 + 0.8 * d), 3))
        out[nid] = best
    return out


def line_scores(lines, ctx: "ChangeContext", nodeids, function_trace, near_miss: float = 0.5, side: str = "old"):
    """Benchmark coverage comes from the baseline tree, so by default compare against old-side lines."""
    changed = ctx.changed_lines_old if side == "old" else ctx.changed_lines
    return _core_line_scores(lines, changed, nodeids, function_trace, near_miss)


class LexicalSemanticScorer:
    """Offline stand-in for GenAI semantic scoring.

    Scores a test by IDF-weighted overlap between the tokens of the change
    (changed lines weigh 1.0, diff context 0.25, modified function names 2.0)
    and the tokens of the test's own source. Numeric literals shared between the
    change and the test (typical boundary values) get a 2x bonus. It is a *proxy*
    so the benchmark can run without an API key; swap in Gemini via ``--semantic gemini``.
    """

    name = "lexical-proxy"

    def score(self, tests: Dict[str, TestInfo], ctx: ChangeContext) -> Dict[str, float]:
        n = max(len(tests), 1)
        df: Counter = Counter()
        for info in tests.values():
            df.update(set(info.tokens))
        raw: Dict[str, float] = {}
        for nid, info in tests.items():
            toks = set(info.tokens)
            s = 0.0
            for t, w in ctx.changed_tokens.items():
                if t in toks:
                    idf = math.log(1.0 + n / (1.0 + df[t]))
                    bonus = 2.0 if t[0].isdigit() else 1.0
                    s += w * idf * bonus
            raw[nid] = s
        top = max(raw.values(), default=0.0)
        return {k: (v / top if top > 0 else 0.0) for k, v in raw.items()}


class LegacyNameHeuristicScorer:
    """ChangeEcho's existing offline reasoner. Keyword-matches on test *names*
    ('boundary', 'submit', 'recruiter', ...). Included to quantify benchmark leakage."""

    name = "legacy-name-heuristic"

    def score(self, tests: Dict[str, TestInfo], ctx: ChangeContext) -> Dict[str, float]:
        from src.llm_reasoner import LLMReasoner

        r = LLMReasoner.__new__(LLMReasoner)   # skip __init__ so no API client is created
        res = r._heuristic_reasoning(
            ctx.diff, ctx.modified_functions,
            [f for f, d in ctx.affected.items() if d > 0],
            [info.name for info in tests.values()],
        )
        return {nid: res.test_semantic_scores.get(info.name, 0.0) for nid, info in tests.items()}


class GeminiSemanticScorer:
    """Uses ChangeEcho's LLMReasoner with a Gemini key. Not exercised offline."""

    name = "gemini"

    def score(self, tests: Dict[str, TestInfo], ctx: ChangeContext) -> Dict[str, float]:
        from src.llm_reasoner import LLMReasoner

        r = LLMReasoner()
        if not r.client:
            raise RuntimeError("GEMINI_API_KEY / GOOGLE_API_KEY not set (or google-genai missing).")
        names = [info.name for info in tests.values()]
        res = r._call_gemini(ctx.diff, ctx.modified_functions, [f for f, d in ctx.affected.items() if d > 0], names)
        return {nid: float(res.test_semantic_scores.get(info.name, 0.0)) for nid, info in tests.items()}
