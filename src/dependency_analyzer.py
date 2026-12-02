"""
Dependency Analyzer module: Constructs static call graphs using AST and NetworkX.
"""
import ast
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

try:
    import networkx as nx
except ImportError:
    nx = None


@dataclass
class FunctionNode:
    name: str
    file_path: str
    docstring: Optional[str] = None
    calls: List[str] = field(default_factory=list)


@dataclass
class DependencyAnalysisResult:
    affected_functions: Dict[str, int] = field(default_factory=dict)  # func_name -> distance
    dependency_scores: Dict[str, float] = field(default_factory=dict) # func_name -> normalized score (0.0 - 1.0)
    caller_graph: Dict[str, List[str]] = field(default_factory=dict)  # callee -> list of direct callers
    all_nodes: List[str] = field(default_factory=list)
    call_edges: List[Tuple[str, str]] = field(default_factory=list)   # (caller, callee)


class DependencyAnalyzer:
    """Builds static call graphs across project modules and determines blast radius."""

    def __init__(self, root_dir: str):
        self.root_dir = Path(root_dir)
        self.nodes: Dict[str, FunctionNode] = {}
        self.caller_map: Dict[str, Set[str]] = {}  # callee -> set of callers
        self.call_edges: List[Tuple[str, str]] = []

    def build_call_graph(self) -> None:
        """Parses all Python files under root_dir and extracts function definitions & calls."""
        for py_path in self.root_dir.rglob("*.py"):
            # Skip hidden, cache, and test folders (production graph only)
            # Judge only the path *relative to the project root*; absolute parent
            # folders (e.g. /tmp/.cache or a checkout inside a "tests" directory)
            # must not cause the whole project to be skipped.
            rel_parts = py_path.relative_to(self.root_dir).parts
            if any(p.startswith(".") or p == "__pycache__" or p == "tests" or p.startswith("test_") for p in rel_parts):
                continue
            if py_path.name.startswith("test_"):
                continue
            self._analyze_file(py_path)

    def _analyze_file(self, py_path: Path) -> None:
        try:
            with open(py_path, "r", encoding="utf-8") as f:
                content = f.read()
            tree = ast.parse(content, filename=str(py_path))
        except Exception:
            return

        rel_path = str(py_path.relative_to(self.root_dir)).replace("\\", "/")

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                func_name = node.name
                docstring = ast.get_docstring(node)
                calls = self._extract_calls(node)
                
                fnode = FunctionNode(
                    name=func_name,
                    file_path=rel_path,
                    docstring=docstring,
                    calls=calls
                )
                self.nodes[func_name] = fnode

                for callee in calls:
                    self.caller_map.setdefault(callee, set()).add(func_name)
                    self.call_edges.append((func_name, callee))

    def _extract_calls(self, func_node: ast.AST) -> List[str]:
        """Extracts names of all functions called inside a function AST node."""
        calls = []
        for n in ast.walk(func_node):
            if isinstance(n, ast.Call):
                if isinstance(n.func, ast.Name):
                    calls.append(n.func.id)
                elif isinstance(n.func, ast.Attribute):
                    calls.append(n.func.attr)
        return calls

    def compute_impact(self, modified_function_names: List[str]) -> DependencyAnalysisResult:
        """
        Calculates blast radius and graph distance for each affected function
        using reverse breadth-first search (callee -> callers).
        """
        result = DependencyAnalysisResult()
        result.all_nodes = list(self.nodes.keys())
        result.call_edges = self.call_edges
        result.caller_graph = {k: list(v) for k, v in self.caller_map.items()}

        if not modified_function_names:
            return result

        # BFS from modified functions outward to callers
        distances: Dict[str, int] = {}
        queue = []
        for mf in modified_function_names:
            distances[mf] = 0
            queue.append((mf, 0))

        while queue:
            current, dist = queue.pop(0)
            callers = self.caller_map.get(current, set())
            for caller in callers:
                if caller not in distances or dist + 1 < distances[caller]:
                    distances[caller] = dist + 1
                    queue.append((caller, dist + 1))

        result.affected_functions = distances

        # Calculate normalized dependency scores
        # Distance 0 => 1.0, Distance 1 => 0.60, Distance 2 => 0.40, Distance 3+ => 0.20
        for func_name, dist in distances.items():
            score = 1.0 / (1.0 + (dist * 0.7))
            result.dependency_scores[func_name] = round(score, 3)

        return result
