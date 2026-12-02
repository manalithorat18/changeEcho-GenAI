"""
Change Understanding Agent for ChangeEcho.

Purpose:
- Understand what the developer actually changed.
- Reads the Git diff and changed functions via ChangeAnalyzer.
- Identifies boundary changes, deleted conditions, modified return values, and changed API behavior.
- Produces a structured summary of the intended change and possible unintended behavior.
- Uses change_analyzer.py as its empirical evidence source.
- Grounds findings in the Supervisor Agent's Evidence Ledger.
"""
from __future__ import annotations

import ast
import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from src.agents.base import AgentResult, AgentState, AgentStatus, BaseAgent, EvidenceItem
from src.change_analyzer import ChangeAnalysisResult, ChangeAnalyzer, ModifiedFunction
from src.config import DEFAULT_CONFIG, ChangeEchoConfig


@dataclass
class BoundaryChangeDetail:
    operator_mutation: str
    old_operator: str
    new_operator: str
    category: str  # e.g., "EXCLUSIVE_EXCLUSION", "INCLUSIVE_EXPANSION", "EQUALITY_INVERSION"
    affected_boundary: str  # Description of values at the threshold
    description: str


@dataclass
class ConditionMutationDetail:
    kind: str  # "DELETED_CONDITION", "MODIFIED_CONDITION", "ADDED_CONDITION"
    file_path: str
    function_name: str
    line_number: Optional[int]
    old_snippet: str
    new_snippet: str
    description: str


@dataclass
class ReturnValueMutationDetail:
    file_path: str
    function_name: str
    old_return: str
    new_return: str
    description: str


@dataclass
class ApiSignatureMutationDetail:
    file_path: str
    function_name: str
    old_signature: str
    new_signature: str
    description: str


@dataclass
class ChangeUnderstandingData:
    intended_change: str = ""
    unintended_risk: str = ""
    risk_level: str = "LOW"  # LOW, MEDIUM, HIGH, CRITICAL
    semantic_category: str = "GENERAL_LOGIC"
    modified_functions: List[Dict[str, Any]] = field(default_factory=list)
    boundary_changes: List[Dict[str, Any]] = field(default_factory=list)
    condition_mutations: List[Dict[str, Any]] = field(default_factory=list)
    return_mutations: List[Dict[str, Any]] = field(default_factory=list)
    api_signature_mutations: List[Dict[str, Any]] = field(default_factory=list)
    evidence_ids: List[str] = field(default_factory=list)
    detected_hints: List[str] = field(default_factory=list)


class ChangeUnderstandingAgent(BaseAgent):
    """
    Worker Agent: Specializes in deep syntactic and semantic comprehension
    of source code modifications.
    """

    def __init__(self, config: Optional[ChangeEchoConfig] = None):
        super().__init__(
            name="change_understanding",
            description="Analyzes Git diff and AST changes to infer intended modifications, boundary risks, and unintended regressions."
        )
        self.config = config or DEFAULT_CONFIG
        self.client = None
        self._init_genai_client()

    def _init_genai_client(self) -> None:
        if os.environ.get("CHANGEECHO_OFFLINE", "").lower() in ("1", "true", "yes"):
            self.client = None
            return
        api_key = self.config.get_api_key()
        if api_key:
            try:
                from google import genai
                self.client = genai.Client(api_key=api_key)
            except Exception:
                self.client = None

    def run(self, state: AgentState) -> AgentResult:
        start_time = time.time()
        state.log_event(self.name, "Starting Change Understanding analysis")

        diff_text = state.raw_diff or ""
        if not diff_text.strip():
            state.add_uncertainty(
                topic="Empty Git Diff",
                level="HIGH",
                reason="No diff was provided to the Change Understanding Agent.",
                recommendation="Provide an uncommitted git diff, commit patch, or custom diff text."
            )
            return AgentResult(
                agent_name=self.name,
                status=AgentStatus.COMPLETED,
                summary="No code changes detected in diff.",
                data=asdict(ChangeUnderstandingData(
                    intended_change="No changes submitted.",
                    unintended_risk="None.",
                    risk_level="LOW"
                )),
                execution_time_ms=(time.time() - start_time) * 1000,
                source="OFFLINE_HEURISTIC"
            )

        # Step 1: Use ChangeAnalyzer to extract AST functions & modified line sets
        repo_root = Path(state.project_root) if state.project_root else Path.cwd()
        analyzer = ChangeAnalyzer(repo_root=str(repo_root))
        analysis_result = analyzer.parse_diff(diff_text)

        # Register raw diff evidence in state
        diff_ev = state.add_evidence(
            source_type="GIT_DIFF",
            location="working_tree",
            snippet=diff_text[:1500] + ("..." if len(diff_text) > 1500 else ""),
            description=f"Unified diff affecting {len(analysis_result.modified_files)} file(s)",
            metadata={"modified_files": analysis_result.modified_files},
            prefix="ev_diff"
        )
        collected_evidence_ids = [diff_ev.id]

        # Step 2: Register AST Function evidence
        mod_funcs_dicts = []
        for fn in analysis_result.modified_functions:
            fn_ev = state.add_evidence(
                source_type="AST_FUNCTION",
                location=f"{fn.file_path}:{fn.start_line}-{fn.end_line}",
                snippet=fn.diff_snippet[:600] if fn.diff_snippet else "",
                description=f"Function '{fn.function_name}' modified in lines {fn.start_line}..{fn.end_line}",
                metadata={
                    "function_name": fn.function_name,
                    "file_path": fn.file_path,
                    "is_boundary_change": fn.is_boundary_change,
                    "operator_mutation": fn.operator_mutation
                },
                prefix="ev_ast"
            )
            collected_evidence_ids.append(fn_ev.id)
            mod_funcs_dicts.append({
                "file_path": fn.file_path,
                "function_name": fn.function_name,
                "start_line": fn.start_line,
                "end_line": fn.end_line,
                "is_boundary_change": fn.is_boundary_change,
                "operator_mutation": fn.operator_mutation,
                "evidence_id": fn_ev.id
            })

        # Step 3: Deep Pattern Mining (Boundary, Condition Deletion, Return, API Signatures)
        boundary_details = self._detect_boundary_changes(diff_text, analysis_result, state, collected_evidence_ids)
        condition_mutations = self._detect_condition_mutations(diff_text, analysis_result, state, collected_evidence_ids)
        return_mutations = self._detect_return_mutations(diff_text, analysis_result, state, collected_evidence_ids)
        api_mutations = self._detect_api_signature_mutations(diff_text, state, collected_evidence_ids)

        # Step 4: Semantic Synthesis (LLM or Heuristic)
        synthesis = self._synthesize_understanding(
            diff_text=diff_text,
            analysis_result=analysis_result,
            boundary_details=boundary_details,
            condition_mutations=condition_mutations,
            return_mutations=return_mutations,
            api_mutations=api_mutations
        )

        # Determine overall risk level
        risk_level = "LOW"
        if boundary_details:
            risk_level = "CRITICAL"
        elif condition_mutations or api_mutations:
            risk_level = "HIGH"
        elif return_mutations:
            risk_level = "MEDIUM"

        # Determine semantic category
        if boundary_details:
            category = "BOUNDARY_CONDITION_CHANGE"
        elif condition_mutations:
            category = "CONTROL_FLOW_MUTATION"
        elif api_mutations:
            category = "API_SIGNATURE_MODIFICATION"
        elif return_mutations:
            category = "RETURN_VALUE_ALTERATION"
        else:
            category = "INTERNAL_LOGIC_UPDATE"

        data = ChangeUnderstandingData(
            intended_change=synthesis["intended_change"],
            unintended_risk=synthesis["unintended_risk"],
            risk_level=risk_level,
            semantic_category=category,
            modified_functions=mod_funcs_dicts,
            boundary_changes=[asdict(b) for b in boundary_details],
            condition_mutations=[asdict(c) for c in condition_mutations],
            return_mutations=[asdict(r) for r in return_mutations],
            api_signature_mutations=[asdict(a) for a in api_mutations],
            evidence_ids=collected_evidence_ids,
            detected_hints=analysis_result.detected_semantic_hints + synthesis.get("hints", [])
        )

        exec_time = (time.time() - start_time) * 1000
        summary_msg = (
            f"Analyzed {len(analysis_result.modified_files)} file(s) and {len(analysis_result.modified_functions)} function(s). "
            f"Intended: {data.intended_change} | Risk ({data.risk_level}): {data.unintended_risk}"
        )

        state.log_event(self.name, "Change Understanding analysis completed", {"risk_level": risk_level})

        return AgentResult(
            agent_name=self.name,
            status=AgentStatus.COMPLETED,
            summary=summary_msg,
            data=asdict(data),
            evidence_ids=collected_evidence_ids,
            uncertainties=[],
            execution_time_ms=exec_time,
            source=synthesis.get("source", "OFFLINE_HEURISTIC")
        )

    # -------------------------------------------------------------------------
    # Empirical Pattern Detectors
    # -------------------------------------------------------------------------

    def _detect_boundary_changes(
        self,
        diff_text: str,
        analysis_result: ChangeAnalysisResult,
        state: AgentState,
        evidence_ids: List[str]
    ) -> List[BoundaryChangeDetail]:
        """Detects inclusive/exclusive boundary flips and numerical threshold shifts."""
        details: List[BoundaryChangeDetail] = []

        removed_lines = [l[1:].strip() for l in diff_text.splitlines() if l.startswith("-") and not l.startswith("---")]
        added_lines = [l[1:].strip() for l in diff_text.splitlines() if l.startswith("+") and not l.startswith("+++")]

        removed_str = " ".join(removed_lines)
        added_str = " ".join(added_lines)

        mutations = [
            (">=", ">", "EXCLUSIVE_EXCLUSION", "Value exactly equal to threshold is now rejected/excluded."),
            ("<=", "<", "EXCLUSIVE_EXCLUSION", "Value exactly equal to upper threshold is now rejected/excluded."),
            (">", ">=", "INCLUSIVE_EXPANSION", "Value exactly equal to threshold is now accepted/included."),
            ("<", "<=", "INCLUSIVE_EXPANSION", "Value exactly equal to threshold is now accepted/included."),
            ("==", "!=", "EQUALITY_INVERSION", "Equality flipped to inequality."),
            ("!=", "==", "EQUALITY_INVERSION", "Inequality flipped to equality."),
        ]

        for old_op, new_op, cat, desc in mutations:
            # Look for operator mutation between removed and added lines
            if old_op in removed_str and new_op in added_str:
                # Find matching function context if available
                fn_ctx = analysis_result.modified_functions[0].function_name if analysis_result.modified_functions else "unknown"
                detail = BoundaryChangeDetail(
                    operator_mutation=f"{old_op} -> {new_op}",
                    old_operator=old_op,
                    new_operator=new_op,
                    category=cat,
                    affected_boundary=f"Inputs where comparison operands evaluate to equal ({fn_ctx})",
                    description=desc
                )
                details.append(detail)

                ev = state.add_evidence(
                    source_type="SYNTACTIC_MUTATION",
                    location=f"operator:{old_op}->{new_op}",
                    snippet=f"- {old_op}\n+ {new_op}",
                    description=f"Boundary operator mutation {old_op} -> {new_op}: {desc}",
                    metadata={"category": cat, "old_operator": old_op, "new_operator": new_op},
                    prefix="ev_boundary"
                )
                evidence_ids.append(ev.id)
                break  # Record primary mutation

        return details

    def _detect_condition_mutations(
        self,
        diff_text: str,
        analysis_result: ChangeAnalysisResult,
        state: AgentState,
        evidence_ids: List[str]
    ) -> List[ConditionMutationDetail]:
        """Detects removed, added, or modified conditional checks (if / elif / while)."""
        mutations: List[ConditionMutationDetail] = []

        lines = diff_text.splitlines()
        for i, line in enumerate(lines):
            if line.startswith("-") and not line.startswith("---"):
                cleaned = line[1:].strip()
                if cleaned.startswith(("if ", "elif ", "while ", "assert ")):
                    # Check if next line is a replacement (+) or pure deletion
                    next_line = lines[i + 1] if i + 1 < len(lines) else ""
                    kind = "MODIFIED_CONDITION" if next_line.startswith("+") and not next_line.startswith("+++") else "DELETED_CONDITION"
                    new_snip = next_line[1:].strip() if kind == "MODIFIED_CONDITION" else ""

                    desc = (
                        f"Conditional check modified: '{cleaned}' -> '{new_snip}'"
                        if kind == "MODIFIED_CONDITION"
                        else f"Conditional check deleted: '{cleaned}'"
                    )

                    file_ctx = analysis_result.modified_files[0] if analysis_result.modified_files else "unknown"
                    fn_ctx = analysis_result.modified_functions[0].function_name if analysis_result.modified_functions else "unknown"

                    mut = ConditionMutationDetail(
                        kind=kind,
                        file_path=file_ctx,
                        function_name=fn_ctx,
                        line_number=None,
                        old_snippet=cleaned,
                        new_snippet=new_snip,
                        description=desc
                    )
                    mutations.append(mut)

                    ev = state.add_evidence(
                        source_type="SYNTACTIC_MUTATION",
                        location=f"{file_ctx}:{fn_ctx}",
                        snippet=f"- {cleaned}" + (f"\n+ {new_snip}" if new_snip else ""),
                        description=desc,
                        metadata={"kind": kind},
                        prefix="ev_condition"
                    )
                    evidence_ids.append(ev.id)

        return mutations

    def _detect_return_mutations(
        self,
        diff_text: str,
        analysis_result: ChangeAnalysisResult,
        state: AgentState,
        evidence_ids: List[str]
    ) -> List[ReturnValueMutationDetail]:
        """Detects modifications to return statements."""
        mutations: List[ReturnValueMutationDetail] = []
        lines = diff_text.splitlines()

        for i, line in enumerate(lines):
            if line.startswith("-") and not line.startswith("---"):
                cleaned = line[1:].strip()
                if cleaned.startswith("return "):
                    # Check if followed by '+' return
                    next_line = lines[i + 1] if i + 1 < len(lines) else ""
                    if next_line.startswith("+") and not next_line.startswith("+++") and "return " in next_line:
                        new_ret = next_line[1:].strip()
                        file_ctx = analysis_result.modified_files[0] if analysis_result.modified_files else "unknown"
                        fn_ctx = analysis_result.modified_functions[0].function_name if analysis_result.modified_functions else "unknown"

                        desc = f"Return expression changed from '{cleaned}' to '{new_ret}'"
                        mut = ReturnValueMutationDetail(
                            file_path=file_ctx,
                            function_name=fn_ctx,
                            old_return=cleaned,
                            new_return=new_ret,
                            description=desc
                        )
                        mutations.append(mut)

                        ev = state.add_evidence(
                            source_type="SYNTACTIC_MUTATION",
                            location=f"{file_ctx}:{fn_ctx}",
                            snippet=f"- {cleaned}\n+ {new_ret}",
                            description=desc,
                            metadata={"old_return": cleaned, "new_return": new_ret},
                            prefix="ev_return"
                        )
                        evidence_ids.append(ev.id)

        return mutations

    def _detect_api_signature_mutations(
        self,
        diff_text: str,
        state: AgentState,
        evidence_ids: List[str]
    ) -> List[ApiSignatureMutationDetail]:
        """Detects changes in function definitions and parameter lists."""
        mutations: List[ApiSignatureMutationDetail] = []
        lines = diff_text.splitlines()

        for i, line in enumerate(lines):
            if line.startswith("-") and not line.startswith("---"):
                cleaned = line[1:].strip()
                if cleaned.startswith("def ") or cleaned.startswith("async def "):
                    next_line = lines[i + 1] if i + 1 < len(lines) else ""
                    if next_line.startswith("+") and not next_line.startswith("+++") and ("def " in next_line or "async def " in next_line):
                        new_sig = next_line[1:].strip()
                        desc = f"Function signature mutated from '{cleaned}' to '{new_sig}'"
                        fn_name = cleaned.split("(")[0].replace("def ", "").replace("async ", "").strip()
                        mut = ApiSignatureMutationDetail(
                            file_path="diff",
                            function_name=fn_name,
                            old_signature=cleaned,
                            new_signature=new_sig,
                            description=desc
                        )
                        mutations.append(mut)

                        ev = state.add_evidence(
                            source_type="SYNTACTIC_MUTATION",
                            location=f"signature:{fn_name}",
                            snippet=f"- {cleaned}\n+ {new_sig}",
                            description=desc,
                            metadata={"function_name": fn_name},
                            prefix="ev_sig"
                        )
                        evidence_ids.append(ev.id)

        return mutations

    # -------------------------------------------------------------------------
    # Semantic Synthesis (GenAI + Offline Heuristic Fallback)
    # -------------------------------------------------------------------------

    def _synthesize_understanding(
        self,
        diff_text: str,
        analysis_result: ChangeAnalysisResult,
        boundary_details: List[BoundaryChangeDetail],
        condition_mutations: List[ConditionMutationDetail],
        return_mutations: List[ReturnValueMutationDetail],
        api_mutations: List[ApiSignatureMutationDetail]
    ) -> Dict[str, Any]:
        """Synthesizes high-level developer understanding via Gemini or deterministic heuristics."""
        if self.client:
            try:
                return self._call_gemini_understanding(
                    diff_text=diff_text,
                    analysis_result=analysis_result,
                    boundary_details=boundary_details,
                    condition_mutations=condition_mutations,
                    return_mutations=return_mutations,
                    api_mutations=api_mutations
                )
            except Exception:
                pass

        return self._heuristic_understanding(
            diff_text=diff_text,
            analysis_result=analysis_result,
            boundary_details=boundary_details,
            condition_mutations=condition_mutations,
            return_mutations=return_mutations,
            api_mutations=api_mutations
        )

    def _call_gemini_understanding(
        self,
        diff_text: str,
        analysis_result: ChangeAnalysisResult,
        boundary_details: List[BoundaryChangeDetail],
        condition_mutations: List[ConditionMutationDetail],
        return_mutations: List[ReturnValueMutationDetail],
        api_mutations: List[ApiSignatureMutationDetail]
    ) -> Dict[str, Any]:
        prompt = f"""You are the Change Understanding Agent for ChangeEcho, an evidence-guided regression testing system.
Your job is to analyze this code change and provide a clear, developer-facing explanation of:
1. The intended change (what the developer meant to do).
2. The unintended risk (potential side-effects, boundary regressions, or unexpected breakages).

EVIDENCE EXTRACTED FROM CODE:
- Modified Files: {analysis_result.modified_files}
- Modified Functions: {[f.function_name for f in analysis_result.modified_functions]}
- Boundary Mutations: {[asdict(b) for b in boundary_details]}
- Condition Mutations: {[asdict(c) for c in condition_mutations]}
- Return Mutations: {[asdict(r) for r in return_mutations]}
- API Signature Mutations: {[asdict(a) for a in api_mutations]}

RAW GIT DIFF:
{diff_text}

Respond strictly with a JSON object with this schema:
{{
  "intended_change": "Clear 1-2 sentence explanation of the developer's intent.",
  "unintended_risk": "Precise explanation of subtle boundary shifts or regressions (e.g. 'The eligibility condition changed from >= to >. Students whose CGPA exactly matches the minimum requirement may now be rejected.').",
  "hints": ["concrete observation 1", "concrete observation 2"]
}}
"""
        response = self.client.models.generate_content(
            model=self.config.gemini_model_name,
            contents=prompt
        )
        text = response.text.strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\n", "", text)
            text = re.sub(r"\n```$", "", text)

        parsed = json.loads(text)
        return {
            "intended_change": parsed.get("intended_change", ""),
            "unintended_risk": parsed.get("unintended_risk", ""),
            "hints": parsed.get("hints", []),
            "source": "GEMINI_API"
        }

    def _heuristic_understanding(
        self,
        diff_text: str,
        analysis_result: ChangeAnalysisResult,
        boundary_details: List[BoundaryChangeDetail],
        condition_mutations: List[ConditionMutationDetail],
        return_mutations: List[ReturnValueMutationDetail],
        api_mutations: List[ApiSignatureMutationDetail]
    ) -> Dict[str, Any]:
        """High-precision offline deterministic heuristic engine."""
        hints = []
        mod_fn_names = [f.function_name for f in analysis_result.modified_functions] or ["target function"]
        fn_str = ", ".join(mod_fn_names)

        # 1. Boundary Operator Mutation
        if boundary_details:
            b = boundary_details[0]
            if b.old_operator == ">=" and b.new_operator == ">":
                intended = f"Restricted comparison operator from inclusive (>=) to strictly greater-than (>) in '{fn_str}'."
                unintended = (
                    f"The eligibility condition changed from >= to >. "
                    f"Candidates whose metric exactly matches the minimum threshold requirement may now be rejected."
                )
                hints.append("Boundary threshold point (cgpa == min_cgpa) flips from True to False.")
            elif b.old_operator == "<=" and b.new_operator == "<":
                intended = f"Tightened upper bound comparison from inclusive (<=) to strict (<) in '{fn_str}'."
                unintended = (
                    f"Inputs that exactly equal the upper bound threshold will now fail validation or branch differently."
                )
                hints.append("Upper bound boundary condition excluded.")
            elif b.old_operator == ">" and b.new_operator == ">=":
                intended = f"Relaxed comparison operator from strictly greater (>) to inclusive (>=) in '{fn_str}'."
                unintended = (
                    f"Inputs exactly at the threshold are now admitted. Verify downstream capacity and assumptions."
                )
            elif b.old_operator == "<" and b.new_operator == "<=":
                intended = f"Relaxed upper comparison from strict (<) to inclusive (<=) in '{fn_str}'."
                unintended = (
                    f"Inputs exactly equal to the upper limit are now admitted."
                )
            else:
                intended = f"Mutated comparison operator {b.operator_mutation} in '{fn_str}'."
                unintended = f"Boundary behavior has changed: {b.description}."
            return {
                "intended_change": intended,
                "unintended_risk": unintended,
                "hints": hints,
                "source": "OFFLINE_HEURISTIC"
            }

        # 2. Return statement mutation
        if return_mutations:
            r = return_mutations[0]
            intended = f"Modified return expression in '{r.function_name}': {r.description}."
            unintended = f"Callers expecting the previous return format or value range may receive altered responses."
            hints.append(f"Return expression changed in {r.file_path}")
            return {
                "intended_change": intended,
                "unintended_risk": unintended,
                "hints": hints,
                "source": "OFFLINE_HEURISTIC"
            }

        # 3. Deleted or Modified Conditions
        if condition_mutations:
            c = condition_mutations[0]
            if c.kind == "DELETED_CONDITION":
                intended = f"Removed guard condition '{c.old_snippet}' in '{c.function_name}'."
                unintended = (
                    f"Removing the check '{c.old_snippet}' allows previously guarded execution flows to proceed, "
                    f"which could cause unhandled states or invalid data processing."
                )
            else:
                intended = f"Altered conditional check in '{c.function_name}'."
                unintended = f"Condition logic was altered, which may change branch coverage for existing test inputs."
            return {
                "intended_change": intended,
                "unintended_risk": unintended,
                "hints": hints,
                "source": "OFFLINE_HEURISTIC"
            }

        # 4. API Signature Mutation
        if api_mutations:
            a = api_mutations[0]
            intended = f"Updated function signature for '{a.function_name}'."
            unintended = f"Existing callers passing arguments according to the old signature may fail with TypeError."
            return {
                "intended_change": intended,
                "unintended_risk": unintended,
                "hints": hints,
                "source": "OFFLINE_HEURISTIC"
            }

        # Default fallback
        return {
            "intended_change": f"Updated implementation logic in {fn_str}.",
            "unintended_risk": "Modified statements may alter behavior for dependent callers or unexercised edge cases.",
            "hints": ["No specific boundary or condition pattern identified; standard regression testing recommended."],
            "source": "OFFLINE_HEURISTIC"
        }
