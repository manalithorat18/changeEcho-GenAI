"""
Impact Investigation Agent for ChangeEcho.

Purpose:
- Discover which functions, modules, and user workflows may be affected.
- Combines the call graph (static dependency analysis) with runtime test traces.
- Finds direct and indirect callers of changed functions across modules.
- Maps affected functions to application workflows.
- Flags cases where static and runtime evidence disagree.
- Registers empirical findings and discrepancies in the Evidence Ledger and Uncertainty Tracker.
"""
from __future__ import annotations

import ast
import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from src.agents.base import AgentResult, AgentState, AgentStatus, BaseAgent, EvidenceItem
from src.config import DEFAULT_CONFIG, ChangeEchoConfig
from src.dependency_analyzer import DependencyAnalysisResult, DependencyAnalyzer
from src.trace_analyzer import ExecutionTracer, TraceMatrix


@dataclass
class CallerImpactDetail:
    function_name: str
    file_path: str
    distance: int  # 0 = modified function, 1 = direct caller, 2+ = indirect caller
    call_chain: List[str]
    dependency_score: float
    runtime_confirmed: bool  # True if verified by a runtime test trace
    associated_workflows: List[str]
    docstring: Optional[str] = None


@dataclass
class WorkflowImpactDetail:
    workflow_name: str
    impact_level: str  # DIRECT, HIGH, MEDIUM, LOW
    entry_functions: List[str]
    affected_files: List[str]
    explanation: str


@dataclass
class EvidenceDiscrepancyDetail:
    kind: str  # UNTESTED_DOWNSTREAM, DYNAMIC_DISPATCH, UNREACHABLE_STATIC_CALL
    function_name: str
    description: str
    uncertainty_level: str  # LOW, MEDIUM, HIGH, CRITICAL
    recommendation: str


@dataclass
class ImpactInvestigationData:
    summary: str = ""
    modified_functions: List[str] = field(default_factory=list)
    direct_callers: List[str] = field(default_factory=list)
    indirect_callers: List[str] = field(default_factory=list)
    affected_modules: List[str] = field(default_factory=list)
    caller_details: List[Dict[str, Any]] = field(default_factory=list)
    workflow_impacts: List[Dict[str, Any]] = field(default_factory=list)
    discrepancies: List[Dict[str, Any]] = field(default_factory=list)
    blast_radius_ratio: float = 0.0
    evidence_ids: List[str] = field(default_factory=list)


class ImpactInvestigationAgent(BaseAgent):
    """
    Worker Agent: Combines static dependency analysis and dynamic execution traces
    to map the multi-hop blast radius and identify affected business workflows.
    """

    def __init__(self, config: Optional[ChangeEchoConfig] = None):
        super().__init__(
            name="impact_investigation",
            description="Computes static and dynamic cross-module impact, maps affected user workflows, and detects evidence discrepancies."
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
        state.log_event(self.name, "Starting Impact Investigation analysis")

        # Retrieve modified functions from Change Understanding Agent if available
        cu_result = state.agent_results.get("change_understanding")
        cu_data = cu_result.data if cu_result else {}
        modified_functions: List[str] = []

        if cu_data and "modified_functions" in cu_data:
            modified_functions = [f["function_name"] for f in cu_data["modified_functions"]]
        elif state.raw_diff:
            # Fallback regex extraction if ChangeUnderstanding wasn't run first
            for line in state.raw_diff.splitlines():
                if "def " in line:
                    match = re.search(r"def\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\(", line)
                    if match:
                        modified_functions.append(match.group(1))

        if not modified_functions:
            state.add_uncertainty(
                topic="No Modified Functions Found",
                level="MEDIUM",
                reason="Impact Investigation could not determine target functions to trace callers from.",
                recommendation="Ensure code diff modifies recognized Python functions."
            )
            return AgentResult(
                agent_name=self.name,
                status=AgentStatus.COMPLETED,
                summary="No modified functions detected; blast radius is empty.",
                data=asdict(ImpactInvestigationData()),
                execution_time_ms=(time.time() - start_time) * 1000,
                source="OFFLINE_HEURISTIC"
            )

        # Step 1: Run Static Dependency Graph Analysis
        root_dir = Path(state.project_root) if state.project_root else Path.cwd()
        # Look for examples or project subfolder if applicable
        sub_root = root_dir / "examples" / "placement_portal"
        search_root = sub_root if sub_root.exists() else root_dir

        dep_analyzer = DependencyAnalyzer(root_dir=str(search_root))
        dep_analyzer.build_call_graph()
        dep_res = dep_analyzer.compute_impact(modified_functions)

        # Step 2: Retrieve Dynamic Execution Traces (from state metadata if available)
        traces: Dict[str, Set[str]] = {}
        if "traces" in state.agent_results:
            trace_data = state.agent_results["traces"].data or {}
            traces = {k: set(v) for k, v in trace_data.items()}

        collected_evidence_ids: List[str] = []

        # Step 3: Classify Direct and Indirect Callers & Build Call Chains
        caller_details: List[CallerImpactDetail] = []
        direct_callers: List[str] = []
        indirect_callers: List[str] = []
        affected_modules: Set[str] = set()

        for func_name, distance in dep_res.affected_functions.items():
            if distance == 0:
                continue  # Skip root changed functions
            node = dep_analyzer.nodes.get(func_name)
            file_path = node.file_path if node else "unknown"
            if file_path != "unknown":
                affected_modules.add(str(Path(file_path).parts[0]) if Path(file_path).parts else file_path)

            if distance == 1:
                direct_callers.append(func_name)
            else:
                indirect_callers.append(func_name)

            # Build call chain path to root modified function
            chain = self._reconstruct_call_chain(func_name, modified_functions, dep_analyzer)

            # Check if verified by runtime test traces
            runtime_confirmed = False
            if traces:
                runtime_confirmed = any(func_name in fns for fns in traces.values())
            else:
                # If traces not yet captured in state, we check if node exists
                runtime_confirmed = False

            workflows = self._infer_workflows_for_function(func_name, node.docstring if node else "")

            detail = CallerImpactDetail(
                function_name=func_name,
                file_path=file_path,
                distance=distance,
                call_chain=chain,
                dependency_score=dep_res.dependency_scores.get(func_name, 0.0),
                runtime_confirmed=runtime_confirmed,
                associated_workflows=workflows,
                docstring=node.docstring if node else None
            )
            caller_details.append(detail)

            # Register EvidenceItem for cross-module caller
            ev = state.add_evidence(
                source_type="CALL_GRAPH",
                location=f"{file_path}:{func_name}",
                snippet=f"{func_name}() calls {' -> '.join(chain)}",
                description=f"{'Direct' if distance == 1 else 'Indirect'} caller (distance {distance}) of {', '.join(modified_functions)}",
                metadata={
                    "distance": distance,
                    "call_chain": chain,
                    "dependency_score": detail.dependency_score,
                    "runtime_confirmed": runtime_confirmed
                },
                prefix="ev_impact"
            )
            collected_evidence_ids.append(ev.id)

        # Step 4: Map Affected Functions to High-Level Business Workflows
        workflow_impacts = self._map_to_workflows(
            modified_functions=modified_functions,
            caller_details=caller_details,
            dep_analyzer=dep_analyzer
        )

        # Step 5: Detect Evidence Discrepancies (Static vs Runtime)
        discrepancies = self._detect_discrepancies(
            caller_details=caller_details,
            traces=traces,
            state=state
        )

        # Calculate blast radius ratio
        total_nodes = len(dep_res.all_nodes) or 1
        affected_count = len(dep_res.affected_functions)
        blast_radius_ratio = round(affected_count / total_nodes, 3)

        # Step 6: Generate Explainable Impact Narrative (GenAI or Heuristic)
        summary_text = self._synthesize_impact_narrative(
            modified_functions=modified_functions,
            direct_callers=direct_callers,
            indirect_callers=indirect_callers,
            workflow_impacts=workflow_impacts,
            discrepancies=discrepancies
        )

        data = ImpactInvestigationData(
            summary=summary_text,
            modified_functions=modified_functions,
            direct_callers=direct_callers,
            indirect_callers=indirect_callers,
            affected_modules=sorted(list(affected_modules)),
            caller_details=[asdict(c) for c in caller_details],
            workflow_impacts=[asdict(w) for w in workflow_impacts],
            discrepancies=[asdict(d) for d in discrepancies],
            blast_radius_ratio=blast_radius_ratio,
            evidence_ids=collected_evidence_ids
        )

        exec_time = (time.time() - start_time) * 1000
        state.log_event(
            self.name,
            "Impact Investigation completed",
            {
                "direct_callers": len(direct_callers),
                "indirect_callers": len(indirect_callers),
                "workflows": len(workflow_impacts),
                "discrepancies": len(discrepancies)
            }
        )

        return AgentResult(
            agent_name=self.name,
            status=AgentStatus.COMPLETED,
            summary=summary_text,
            data=asdict(data),
            evidence_ids=collected_evidence_ids,
            uncertainties=state.uncertainties,
            execution_time_ms=exec_time,
            source="GEMINI_API" if self.client else "OFFLINE_HEURISTIC"
        )

    # -------------------------------------------------------------------------
    # Helper Algorithms
    # -------------------------------------------------------------------------

    def _reconstruct_call_chain(
        self,
        target_caller: str,
        roots: List[str],
        dep_analyzer: DependencyAnalyzer
    ) -> List[str]:
        """Traces the shortest invocation path from target caller down to root modified function."""
        # BFS through forward calls from target_caller towards roots
        queue: List[List[str]] = [[target_caller]]
        visited: Set[str] = {target_caller}

        while queue:
            path = queue.pop(0)
            current = path[-1]

            node = dep_analyzer.nodes.get(current)
            if not node:
                continue

            for callee in node.calls:
                if callee in roots:
                    return path + [callee]
                if callee not in visited:
                    visited.add(callee)
                    queue.append(path + [callee])

        return [target_caller] + roots[:1]

    def _infer_workflows_for_function(self, func_name: str, docstring: str) -> List[str]:
        """Maps a function name and docstring to business workflow domains."""
        workflows = []
        name_lower = func_name.lower()
        doc_lower = (docstring or "").lower()

        patterns = [
            (r"(submit|apply|application)", "Student Application Submission"),
            (r"(recruiter|candidate|listing|shortlist|eligible_students)", "Recruiter Candidate Listing"),
            (r"(score|rating|rank|calculate)", "Eligibility & Rank Calculation"),
            (r"(profile|student_info|user)", "Student Profile Management"),
            (r"(notify|notification|email|alert)", "Notification & Alert Workflow"),
            (r"(auth|login|session|token)", "Authentication & Access Control"),
        ]

        for regex, wf in patterns:
            if re.search(regex, name_lower) or re.search(regex, doc_lower):
                workflows.append(wf)

        if not workflows:
            workflows.append(f"General {func_name.replace('_', ' ').title()} Workflow")

        return workflows

    def _map_to_workflows(
        self,
        modified_functions: List[str],
        caller_details: List[CallerImpactDetail],
        dep_analyzer: DependencyAnalyzer
    ) -> List[WorkflowImpactDetail]:
        """Groups affected functions into high-level user and business workflows."""
        wf_map: Dict[str, Dict[str, Any]] = {}

        for detail in caller_details:
            for wf in detail.associated_workflows:
                if wf not in wf_map:
                    wf_map[wf] = {
                        "entry_functions": set(),
                        "affected_files": set(),
                        "min_distance": 999
                    }
                wf_map[wf]["entry_functions"].add(detail.function_name)
                wf_map[wf]["affected_files"].add(detail.file_path)
                wf_map[wf]["min_distance"] = min(wf_map[wf]["min_distance"], detail.distance)

        impacts: List[WorkflowImpactDetail] = []
        for wf_name, meta in wf_map.items():
            dist = meta["min_distance"]
            if dist == 1:
                level = "HIGH"
                desc = (
                    f"Direct downstream workflow: Calling '{', '.join(modified_functions)}' directly. "
                    f"Behavioral regressions in threshold or return logic will immediately surface here."
                )
            elif dist == 2:
                level = "MEDIUM"
                desc = (
                    f"Indirect downstream workflow (distance {dist}): Operates through intermediate callers. "
                    f"May experience propagated filtering errors or altered candidate pools."
                )
            else:
                level = "LOW"
                desc = f"Distant workflow (distance {dist}): Mild potential for propagated state change."

            impacts.append(WorkflowImpactDetail(
                workflow_name=wf_name,
                impact_level=level,
                entry_functions=sorted(list(meta["entry_functions"])),
                affected_files=sorted(list(meta["affected_files"])),
                explanation=desc
            ))

        return sorted(impacts, key=lambda w: {"HIGH": 0, "MEDIUM": 1, "LOW": 2}.get(w.impact_level, 3))

    def _detect_discrepancies(
        self,
        caller_details: List[CallerImpactDetail],
        traces: Dict[str, Set[str]],
        state: AgentState
    ) -> List[EvidenceDiscrepancyDetail]:
        """Flags mismatches between static predictions and runtime execution."""
        discrepancies: List[EvidenceDiscrepancyDetail] = []

        if not traces:
            # When no runtime traces exist yet in state, warn about unverified static blast radius
            untested_funcs = [c.function_name for c in caller_details if c.distance <= 1]
            if untested_funcs:
                disc = EvidenceDiscrepancyDetail(
                    kind="UNTESTED_DOWNSTREAM",
                    function_name=", ".join(untested_funcs),
                    description=(
                        f"Static call graph identified direct callers ({', '.join(untested_funcs)}), "
                        f"but no dynamic test traces have been recorded to empirically confirm runtime execution."
                    ),
                    uncertainty_level="MEDIUM",
                    recommendation="Execute test suite with runtime tracing enabled to verify real invocation paths."
                )
                discrepancies.append(disc)
                state.add_uncertainty(
                    topic="Unverified Static Call Path",
                    level="MEDIUM",
                    reason=disc.description,
                    recommendation=disc.recommendation
                )
            return discrepancies

        # Compare static callers vs executed functions
        traced_all_functions = set().union(*traces.values())
        for c in caller_details:
            if c.function_name not in traced_all_functions and c.distance == 1:
                disc = EvidenceDiscrepancyDetail(
                    kind="UNTESTED_DOWNSTREAM",
                    function_name=c.function_name,
                    description=(
                        f"Function '{c.function_name}' is a direct static caller of changed code, "
                        f"but zero existing test cases executed it during dynamic trace capture."
                    ),
                    uncertainty_level="HIGH",
                    recommendation=f"Add or select a test case that exercises '{c.function_name}'."
                )
                discrepancies.append(disc)
                state.add_uncertainty(
                    topic=f"Missing Trace Coverage for {c.function_name}",
                    level="HIGH",
                    reason=disc.description,
                    recommendation=disc.recommendation
                )

        return discrepancies

    def _synthesize_impact_narrative(
        self,
        modified_functions: List[str],
        direct_callers: List[str],
        indirect_callers: List[str],
        workflow_impacts: List[WorkflowImpactDetail],
        discrepancies: List[EvidenceDiscrepancyDetail]
    ) -> str:
        """Produces a concise, professional explanation of the cross-module impact."""
        mod_str = ", ".join(modified_functions) or "modified code"
        direct_str = ", ".join(direct_callers) or "None"
        wf_str = ", ".join([w.workflow_name for w in workflow_impacts[:2]]) or "affected workflows"

        narrative = (
            f"Modifications in '{mod_str}' cross module boundaries to affect {len(direct_callers)} direct caller(s) "
            f"({direct_str}) and {len(indirect_callers)} indirect caller(s). "
            f"Primary impacted user workflows include: {wf_str}."
        )

        if discrepancies:
            narrative += f" [!] Attention: {len(discrepancies)} static-runtime evidence gap(s) detected."

        return narrative
