"""Single-token, single-line source mutations applied textually.

Mutations are applied to the raw source text (not via ``ast.unparse``) so the
resulting unified diff touches exactly one line, like a real small code change.
"""
from __future__ import annotations

import ast
import difflib
import random
import re
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List, Optional, Sequence

_ORDER_SWAP = {ast.GtE: (">=", ">"), ast.Gt: (">", ">="), ast.LtE: ("<=", "<"), ast.Lt: ("<", "<=")}
_EQ_SWAP = {ast.Eq: ("==", "!="), ast.NotEq: ("!=", "==")}
_ARITH_SWAP = {
    ast.Add: ("+", "-"),
    ast.Sub: ("-", "+"),
    ast.Mult: ("*", "+"),
    ast.Div: ("/", "*"),
    ast.FloorDiv: ("//", "/"),
}


@dataclass
class MutationSite:
    file: str          # path relative to project root (posix)
    line: int          # 1-based
    col_start: int     # byte offset in the line
    col_end: int
    original: str
    replacement: str
    kind: str          # comparison_boundary | comparison_negation | arithmetic | boolean_logic | negation_removal | constant
    function: str      # enclosing function (qualified by class when applicable)

    def describe(self) -> str:
        return f"{self.file}:{self.line} {self.kind}: {self.original!r} -> {self.replacement!r} in {self.function or '<module>'}"

    def to_dict(self) -> Dict:
        return asdict(self)


class _SiteCollector(ast.NodeVisitor):
    def __init__(self, rel_path: str, lines: List[bytes]):
        self.rel = rel_path
        self.lines = lines
        self.sites: List[MutationSite] = []
        self.scope: List[str] = []

    # -- scope tracking -------------------------------------------------
    def _scoped(self, node, name):
        self.scope.append(name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_ClassDef(self, node):
        self._scoped(node, node.name)

    def visit_FunctionDef(self, node):
        self._scoped(node, node.name)

    visit_AsyncFunctionDef = visit_FunctionDef

    # -- helpers --------------------------------------------------------
    def _func(self) -> str:
        return ".".join(self.scope)

    def _in_test_scope(self) -> bool:
        return any(s.startswith("test_") or s.startswith("Test") for s in self.scope)

    def _add(self, line, c0, c1, original, replacement, kind):
        if self._in_test_scope():
            return
        self.sites.append(MutationSite(self.rel, line, c0, c1, original, replacement, kind, self._func()))

    def _between(self, left, right, token: str, kind: str, replacement: str, word: bool = False):
        """Locate ``token`` on the single line between two operand nodes."""
        if left.end_lineno != right.lineno:
            return
        line = self.lines[left.end_lineno - 1]
        c0, c1 = left.end_col_offset, right.col_offset
        seg = line[c0:c1].decode("utf-8", "replace")
        if "#" in seg:
            return
        if word:
            m = re.search(rf"\b{re.escape(token)}\b", seg)
            pos = m.start() if m else -1
        else:
            pos = seg.find(token)
        if pos < 0:
            return
        start = c0 + len(seg[:pos].encode("utf-8"))
        self._add(left.end_lineno, start, start + len(token.encode()), token, replacement, kind)

    # -- mutation operators --------------------------------------------
    def visit_Compare(self, node):
        left = node.left
        for op, comp in zip(node.ops, node.comparators):
            if type(op) in _ORDER_SWAP:
                tok, rep = _ORDER_SWAP[type(op)]
                self._between(left, comp, tok, "comparison_boundary", rep)
            elif type(op) in _EQ_SWAP:
                tok, rep = _EQ_SWAP[type(op)]
                self._between(left, comp, tok, "comparison_negation", rep)
            left = comp
        self.generic_visit(node)

    def visit_BinOp(self, node):
        if type(node.op) in _ARITH_SWAP:
            tok, rep = _ARITH_SWAP[type(node.op)]
            # skip string/bytes formatting & concatenation-looking constants
            if not any(isinstance(n, ast.Constant) and isinstance(n.value, (str, bytes)) for n in (node.left, node.right)):
                self._between(node.left, node.right, tok, "arithmetic", rep)
        self.generic_visit(node)

    def visit_BoolOp(self, node):
        tok, rep = ("and", "or") if isinstance(node.op, ast.And) else ("or", "and")
        self._between(node.values[0], node.values[1], tok, "boolean_logic", rep, word=True)
        self.generic_visit(node)

    def visit_UnaryOp(self, node):
        if isinstance(node.op, ast.Not) and node.lineno == node.operand.lineno:
            seg = self.lines[node.lineno - 1][node.col_offset:node.operand.col_offset].decode("utf-8", "replace")
            if seg.strip() == "not":
                self._add(node.lineno, node.col_offset, node.operand.col_offset, seg, "", "negation_removal")
        self.generic_visit(node)

    def visit_Constant(self, node):
        if node.lineno != node.end_lineno:
            return
        v = node.value
        if isinstance(v, bool):
            self._add(node.lineno, node.col_offset, node.end_col_offset, str(v), str(not v), "constant")
        elif isinstance(v, int) and abs(v) < 10**6:
            self._add(node.lineno, node.col_offset, node.end_col_offset, str(v), str(v + 1), "constant")


def enumerate_sites(source: str, rel_path: str) -> List[MutationSite]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    lines = source.encode("utf-8").splitlines(keepends=False)
    collector = _SiteCollector(rel_path, lines)
    collector.visit(tree)
    # verify the located text really matches (guards against odd formatting)
    good = []
    for s in collector.sites:
        text = lines[s.line - 1][s.col_start:s.col_end].decode("utf-8", "replace")
        if s.kind == "constant":
            ok = text == s.original
        elif s.kind == "negation_removal":
            ok = text.strip() == "not"
        else:
            ok = text == s.original
        if ok:
            good.append(s)
    return good


def apply_site(source: str, site: MutationSite) -> str:
    raw = source.encode("utf-8").split(b"\n")
    line = raw[site.line - 1]
    raw[site.line - 1] = line[:site.col_start] + site.replacement.encode() + line[site.col_end:]
    return b"\n".join(raw).decode("utf-8")


def make_diff(rel_path: str, original: str, mutated: str) -> str:
    body = "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            mutated.splitlines(keepends=True),
            fromfile=f"a/{rel_path}",
            tofile=f"b/{rel_path}",
            n=3,
        )
    )
    return f"diff --git a/{rel_path} b/{rel_path}\n{body}"


def collect_sites(project_root: Path, src_paths: Sequence[str]) -> List[MutationSite]:
    """All mutation sites in non-test Python files under ``src_paths`` (files or dirs)."""
    sites: List[MutationSite] = []
    files: List[Path] = []
    for rel in src_paths:
        p = (project_root / rel)
        if p.is_file():
            files.append(p)
        else:
            files.extend(sorted(p.rglob("*.py")))
    for f in files:
        rel = f.relative_to(project_root).as_posix()
        parts = rel.split("/")
        if any(x in ("tests", "test", "testing", "docs", "examples", "benchmarks") for x in parts[:-1]):
            continue
        name = parts[-1]
        if name.startswith("test_") or name.endswith("_test.py") or name in ("conftest.py", "setup.py"):
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        sites.extend(enumerate_sites(text, rel))
    return sites


def sample_sites(sites: List[MutationSite], n: int, seed: int) -> List[MutationSite]:
    """Seeded sample, round-robin across mutation kinds so no operator dominates."""
    rng = random.Random(seed)
    by_kind: Dict[str, List[MutationSite]] = {}
    for s in sites:
        by_kind.setdefault(s.kind, []).append(s)
    for lst in by_kind.values():
        rng.shuffle(lst)
    out: List[MutationSite] = []
    kinds = sorted(by_kind)
    while len(out) < n and any(by_kind.values()):
        for k in kinds:
            if by_kind[k] and len(out) < n:
                out.append(by_kind[k].pop())
    return out
