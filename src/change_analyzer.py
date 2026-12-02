"""
Change Analyzer module: Detects modified lines and maps them to AST function definitions.
"""
import ast
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple


@dataclass
class ModifiedFunction:
    file_path: str
    function_name: str
    start_line: int
    end_line: int
    diff_snippet: str = ""
    is_boundary_change: bool = False
    operator_mutation: Optional[str] = None


@dataclass
class ChangeAnalysisResult:
    modified_files: List[str] = field(default_factory=list)
    modified_functions: List[ModifiedFunction] = field(default_factory=list)
    raw_diff: str = ""
    affected_lines_per_file: Dict[str, Set[int]] = field(default_factory=dict)
    detected_semantic_hints: List[str] = field(default_factory=list)


class ChangeAnalyzer:
    """Analyzes Git diffs and locates modified functions via Python AST."""

    def __init__(self, repo_root: Optional[str] = None):
        self.repo_root = Path(repo_root) if repo_root else Path.cwd()

    def get_git_diff(self, base_ref: Optional[str] = None, path_filter: Optional[str] = None) -> str:
        """Retrieves raw Git diff from working directory or against a base commit, optionally filtered by path."""
        cmd = ["git", "diff"]
        if base_ref:
            cmd.append(base_ref)
        if path_filter:
            cmd.extend(["--", path_filter])
        try:
            res = subprocess.run(
                cmd,
                cwd=str(self.repo_root),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                encoding="utf-8",
                errors="replace",
                check=True
            )
            return res.stdout or ""
        except Exception as e:
            return ""

    def parse_diff(self, diff_text: str) -> ChangeAnalysisResult:
        """
        Parses git diff output, extracts affected files and line numbers,
        and uses AST to identify modified functions.
        """
        result = ChangeAnalysisResult(raw_diff=diff_text)
        if not diff_text.strip():
            return result

        file_diffs = self._split_diff_by_file(diff_text)
        
        for file_path, hunks, hunk_text in file_diffs:
            clean_path = file_path.replace("\\", "/")
            result.modified_files.append(clean_path)
            
            # Collect affected lines (1-indexed) in the target file
            affected_lines = set()
            for old_start, old_count, new_start, new_count in hunks:
                # Track newly modified or target line range
                for line in range(new_start, new_start + max(new_count, 1)):
                    affected_lines.add(line)
            
            result.affected_lines_per_file[clean_path] = affected_lines
            
            # Map lines to AST functions if it's a Python file
            abs_path = self.repo_root / clean_path
            if clean_path.endswith(".py") and abs_path.exists():
                funcs = self._locate_functions_in_file(abs_path, clean_path, affected_lines, hunk_text)
                result.modified_functions.extend(funcs)

        # Check for semantic boundary hints in the overall diff
        self._detect_boundary_mutations(result)
        return result

    def _split_diff_by_file(self, diff_text: str) -> List[Tuple[str, List[Tuple[int, int, int, int]], str]]:
        """Splits git diff text into per-file chunks and parses hunk coordinates."""
        files = []
        current_file = None
        current_hunks = []
        current_lines = []

        hunk_header_re = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

        for line in diff_text.splitlines():
            if line.startswith("diff --git"):
                if current_file and current_hunks:
                    files.append((current_file, current_hunks, "\n".join(current_lines)))
                # Extract target file (b/path)
                parts = line.split(" ")
                current_file = parts[-1].removeprefix("b/") if len(parts) >= 4 else ""
                current_hunks = []
                current_lines = [line]
            elif line.startswith("+++ b/"):
                current_file = line[6:].strip()
                current_lines.append(line)
            else:
                match = hunk_header_re.match(line)
                if match:
                    old_start = int(match.group(1))
                    old_count = int(match.group(2) or 1)
                    new_start = int(match.group(3))
                    new_count = int(match.group(4) or 1)
                    current_hunks.append((old_start, old_count, new_start, new_count))
                if current_file:
                    current_lines.append(line)

        if current_file and current_hunks:
            files.append((current_file, current_hunks, "\n".join(current_lines)))

        return files

    def _locate_functions_in_file(
        self, abs_path: Path, rel_path: str, affected_lines: Set[int], hunk_text: str
    ) -> List[ModifiedFunction]:
        """Uses Python AST to map line numbers to enclosing function definitions."""
        modified_funcs = []
        try:
            with open(abs_path, "r", encoding="utf-8") as f:
                source_code = f.read()
            tree = ast.parse(source_code, filename=str(abs_path))
        except Exception:
            return modified_funcs

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # Ignore generic dunder methods (__init__, __repr__, etc.)
                if node.name.startswith("__") and node.name.endswith("__"):
                    continue

                start = node.lineno
                end = getattr(node, "end_lineno", start)
                # Check overlap with affected lines
                func_lines = set(range(start, end + 1))
                if func_lines.intersection(affected_lines):
                    is_boundary, op_mutation = self._check_operator_mutation(hunk_text)
                    modified_funcs.append(
                        ModifiedFunction(
                            file_path=rel_path,
                            function_name=node.name,
                            start_line=start,
                            end_line=end,
                            diff_snippet=hunk_text,
                            is_boundary_change=is_boundary,
                            operator_mutation=op_mutation,
                        )
                    )
        return modified_funcs

    def _check_operator_mutation(self, hunk_text: str) -> Tuple[bool, Optional[str]]:
        """Inspects diff lines to detect comparison operator boundary mutations."""
        removed_lines = [l[1:] for l in hunk_text.splitlines() if l.startswith("-") and not l.startswith("---")]
        added_lines = [l[1:] for l in hunk_text.splitlines() if l.startswith("+") and not l.startswith("+++")]

        removed_str = " ".join(removed_lines)
        added_str = " ".join(added_lines)

        mutations = [
            (">=", ">", "Greather-than-or-equal mutated to strictly greater-than (Boundary Exclusion)"),
            ("<=", "<", "Less-than-or-equal mutated to strictly less-than (Boundary Exclusion)"),
            (">", ">=", "Strictly greater mutated to greater-or-equal (Boundary Expansion)"),
            ("<", "<=", "Strictly less mutated to less-or-equal (Boundary Expansion)"),
            ("==", "!=", "Equality operator inverted to inequality"),
        ]

        for old_op, new_op, desc in mutations:
            if old_op in removed_str and new_op in added_str:
                return True, f"{old_op} -> {new_op} ({desc})"

        return False, None

    def _detect_boundary_mutations(self, result: ChangeAnalysisResult):
        for func in result.modified_functions:
            if func.is_boundary_change and func.operator_mutation:
                hint = (
                    f"Function '{func.function_name}' in '{func.file_path}' "
                    f"has comparison mutation: {func.operator_mutation}"
                )
                result.detected_semantic_hints.append(hint)
