"""
ChangeEcho Supervisor Agent.

Orchestrator for the Supervisor–Worker multi-agent regression testing architecture.
Coordinates specialized agents, passes structured results, manages the shared
Evidence Ledger, and monitors uncertainty/evidence integrity.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.agents.base import AgentResult, AgentState, AgentStatus, BaseAgent, EvidenceItem, UncertaintyRecord
from src.agents.change_understanding_agent import ChangeUnderstandingAgent
from src.agents.impact_investigation_agent import ImpactInvestigationAgent
from src.agents.test_gap_agent import TestGapAgent
from src.agents.test_strategy_agent import TestStrategyAgent
from src.agents.test_verification_agent import TestVerificationAgent
from src.agents.release_risk_agent import ReleaseRiskAgent
from src.config import DEFAULT_CONFIG, ChangeEchoConfig


@dataclass
class SupervisorPipelineSummary:
    session_id: str
    status: str
    total_execution_time_ms: float
    agents_run: List[str]
    evidence_count: int
    uncertainty_count: int
    change_understanding: Optional[Dict[str, Any]] = None
    impact_investigation: Optional[Dict[str, Any]] = None
    test_gap: Optional[Dict[str, Any]] = None
    test_strategy: Optional[Dict[str, Any]] = None
    test_verification: Optional[Dict[str, Any]] = None
    release_risk: Optional[Dict[str, Any]] = None
    uncertainties: List[Dict[str, Any]] = field(default_factory=list)
    evidence_items: List[Dict[str, Any]] = field(default_factory=list)
    execution_log: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "status": self.status,
            "total_execution_time_ms": round(self.total_execution_time_ms, 2),
            "agents_run": self.agents_run,
            "evidence_count": self.evidence_count,
            "uncertainty_count": self.uncertainty_count,
            "change_understanding": self.change_understanding,
            "impact_investigation": self.impact_investigation,
            "test_gap": self.test_gap,
            "test_strategy": self.test_strategy,
            "test_verification": self.test_verification,
            "release_risk": self.release_risk,
            "uncertainties": self.uncertainties,
            "evidence_items": self.evidence_items,
            "execution_log": self.execution_log,
        }


class ChangeEchoSupervisor:
    """
    Supervisor Agent: Central coordinator for ChangeEcho's multi-agent workflow.
    - Manages agent lifecycle and state transitions.
    - Preserves evidence chains across all analysis stages.
    - Identifies uncertainty, missing data, or cross-agent inconsistencies.
    """

    def __init__(self, config: Optional[ChangeEchoConfig] = None):
        self.config = config or DEFAULT_CONFIG
        self.workers: Dict[str, BaseAgent] = {}
        self._register_default_workers()

    def _register_default_workers(self) -> None:
        """Initializes and registers known specialized agents."""
        self.register_agent(ChangeUnderstandingAgent(config=self.config))
        self.register_agent(ImpactInvestigationAgent(config=self.config))
        self.register_agent(TestGapAgent(config=self.config))
        self.register_agent(TestStrategyAgent(config=self.config))
        self.register_agent(TestVerificationAgent())
        self.register_agent(ReleaseRiskAgent())

    def register_agent(self, agent: BaseAgent) -> None:
        """Registers a worker agent with the supervisor."""
        self.workers[agent.name] = agent

    def create_state(
        self,
        diff_text: str,
        project_root: Optional[str] = None,
        session_id: Optional[str] = None
    ) -> AgentState:
        """Initializes a fresh AgentState with root configuration."""
        state = AgentState(
            project_root=str(project_root) if project_root else "",
            raw_diff=diff_text
        )
        if session_id:
            state.session_id = session_id
        state.log_event("supervisor", f"Initialized session {state.session_id}")
        return state

    def analyze_change(
        self,
        diff_text: str,
        project_root: Optional[str] = None,
        session_id: Optional[str] = None,
        budget_limit: Optional[int] = None
    ) -> Tuple[AgentState, SupervisorPipelineSummary]:
        """
        Coordinates the Multi-Agent pipeline:
        1. Worker 1: ChangeUnderstandingAgent (Syntactic & boundary intent).
        2. Worker 2: ImpactInvestigationAgent (Call graph, multi-hop callers, workflows, discrepancies).
        3. Worker 3: TestGapAgent (Missing regression scenarios and proposed pytest cases).
        4. Worker 4: TestStrategyAgent (Budget-aware test prioritization and tradeoff assessment).
        5. Worker 5: TestVerificationAgent (observed outcomes vs unverified failures).
        6. Worker 6: ReleaseRiskAgent (confirmed results, predicted risks, coverage gaps).
        7. Supervisor sanity audit and evidence ledger tracking.
        """
        start_time = time.time()
        state = self.create_state(diff_text=diff_text, project_root=project_root, session_id=session_id)
        agents_run: List[str] = []

        # Execute Worker 1: Change Understanding Agent
        cu_agent = self.workers.get("change_understanding")
        if not cu_agent:
            raise RuntimeError("ChangeUnderstandingAgent is not registered in supervisor.")

        state.log_event("supervisor", "Dispatching Change Understanding Agent")
        cu_res = cu_agent.run(state)
        state.agent_results[cu_agent.name] = cu_res
        agents_run.append(cu_agent.name)

        # Execute Worker 2: Impact Investigation Agent
        impact_res = None
        impact_agent = self.workers.get("impact_investigation")
        if impact_agent:
            state.log_event("supervisor", "Dispatching Impact Investigation Agent")
            impact_res = impact_agent.run(state)
            state.agent_results[impact_agent.name] = impact_res
            agents_run.append(impact_agent.name)

        # Execute Worker 3: Test Gap and Generation Agent
        gap_res = None
        gap_agent = self.workers.get("test_gap")
        if gap_agent:
            state.log_event("supervisor", "Dispatching Test Gap and Generation Agent")
            gap_res = gap_agent.run(state)
            state.agent_results[gap_agent.name] = gap_res
            agents_run.append(gap_agent.name)

        # Execute Worker 4: Test Strategy Agent
        strategy_res = None
        strategy_agent = self.workers.get("test_strategy")
        if strategy_agent:
            if budget_limit:
                setattr(strategy_agent, "budget_limit", budget_limit)
            state.log_event("supervisor", f"Dispatching Test Strategy Agent (budget: {getattr(strategy_agent, 'budget_limit', 5)})")
            strategy_res = strategy_agent.run(state)
            state.agent_results[strategy_agent.name] = strategy_res
            agents_run.append(strategy_agent.name)

        report_data = AgentResult(
            agent_name="report_data",
            status=AgentStatus.COMPLETED,
            summary="Analysis-only report data; no sandbox outcomes supplied.",
            data={
                "selected_tests": strategy_res.data.get("selected_tests", []) if strategy_res else [],
                "risks": [],
            },
        )
        state.agent_results["report_data"] = report_data

        verification_res = None
        verification_agent = self.workers.get("test_verification")
        if verification_agent:
            state.log_event("supervisor", "Dispatching Test Verification Agent")
            verification_res = verification_agent.run(state)
            state.agent_results[verification_agent.name] = verification_res
            agents_run.append(verification_agent.name)

        release_res = None
        release_agent = self.workers.get("release_risk")
        if release_agent:
            state.log_event("supervisor", "Dispatching Release Risk and Reporting Agent")
            release_res = release_agent.run(state)
            state.agent_results[release_agent.name] = release_res
            agents_run.append(release_agent.name)

        # Evidence & uncertainty cross-audit by supervisor
        self._audit_evidence_integrity(state, cu_res, impact_res, gap_res, strategy_res)

        total_time = (time.time() - start_time) * 1000
        state.log_event("supervisor", "Multi-agent analysis stage complete", {"duration_ms": total_time})

        summary = SupervisorPipelineSummary(
            session_id=state.session_id,
            status="SUCCESS" if cu_res.status == AgentStatus.COMPLETED else "FAILED",
            total_execution_time_ms=total_time,
            agents_run=agents_run,
            evidence_count=len(state.evidence_ledger),
            uncertainty_count=len(state.uncertainties),
            change_understanding=cu_res.data,
            impact_investigation=impact_res.data if impact_res else None,
            test_gap=gap_res.data if gap_res else None,
            test_strategy=strategy_res.data if strategy_res else None,
            test_verification=verification_res.data if verification_res else None,
            release_risk=release_res.data if release_res else None,
            uncertainties=[u.to_dict() for u in state.uncertainties],
            evidence_items=state.get_evidence_list(),
            execution_log=state.execution_log,
        )

        return state, summary

    def _audit_evidence_integrity(
        self,
        state: AgentState,
        cu_res: AgentResult,
        impact_res: Optional[AgentResult] = None,
        gap_res: Optional[AgentResult] = None,
        strategy_res: Optional[AgentResult] = None
    ) -> None:
        """
        Supervisor sanity check:
        Verifies cross-agent consistency between Change Understanding, Impact Investigation,
        Test Gap Analysis, and Test Strategy.
        """
        cu_data = cu_res.data or {}
        mod_funcs = cu_data.get("modified_functions", [])
        boundary_changes = cu_data.get("boundary_changes", [])

        # Check 1: Were functions detected, or did the diff touch non-function code?
        if not mod_funcs and state.raw_diff.strip():
            state.add_uncertainty(
                topic="Module-Level or Non-Function Edit",
                level="MEDIUM",
                reason="The code diff contains modifications, but no enclosing Python AST functions were mapped.",
                recommendation="Verify whether changes are in module-level constants, comments, configuration, or non-Python files."
            )

        # Check 2: Boundary change detected without corresponding unit test hints
        if boundary_changes:
            state.log_event(
                "supervisor",
                "Flagged critical boundary change for downstream Test Gap and Strategy agents",
                {"boundary_changes": boundary_changes}
            )

        # Check 3: Cross-check Impact Investigation callers
        if impact_res and impact_res.data:
            impact_data = impact_res.data
            direct_callers = impact_data.get("direct_callers", [])
            workflows = impact_data.get("workflow_impacts", [])
            if direct_callers and not workflows:
                state.add_uncertainty(
                    topic="Unmapped Business Workflows",
                    level="LOW",
                    reason=f"Direct callers {direct_callers} were identified, but could not be mapped to higher-level business workflows.",
                    recommendation="Review docstrings or module naming conventions."
                )

        # Check 4: Cross-check Test Gap generation
        if gap_res and gap_res.data:
            gap_data = gap_res.data
            gaps_found = gap_data.get("total_gaps_identified", 0)
            if boundary_changes and gaps_found == 0:
                state.add_uncertainty(
                    topic="Uncovered Boundary Mutation",
                    level="HIGH",
                    reason="A boundary operator mutation was detected, but no test gaps were flagged.",
                    recommendation="Ensure TestGapAgent boundary detection rules match the modified operator."
                )

        # Check 5: Cross-check Test Strategy budget tradeoffs
        if strategy_res and strategy_res.data:
            strat_data = strategy_res.data
            tradeoff = strat_data.get("budget_tradeoff") or {}
            if tradeoff.get("coverage_adequacy") == "INSUFFICIENT":
                state.log_event(
                    "supervisor",
                    "Supervisor alert: Test budget severely constrains regression coverage",
                    {"tradeoff": tradeoff}
                )
