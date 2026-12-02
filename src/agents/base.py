"""
Base architecture for ChangeEcho Agentic Multi-Agent System.
Defines AgentState, EvidenceItem, UncertaintyRecord, and BaseAgent.
"""
from __future__ import annotations

import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional


class AgentStatus(str, Enum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


@dataclass
class EvidenceItem:
    """
    Concrete empirical artifact supporting an agent's claim.
    Every finding must trace back to an EvidenceItem.
    """
    id: str
    source_type: str  # e.g., GIT_DIFF, AST_FUNCTION, SYNTACTIC_MUTATION, CALL_GRAPH, RUNTIME_TRACE, PYTEST_RESULT
    location: str     # file, function, line number or range
    snippet: str      # exact code or diff fragment
    description: str  # human-readable explanation of what this evidence establishes
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "source_type": self.source_type,
            "location": self.location,
            "snippet": self.snippet,
            "description": self.description,
            "metadata": self.metadata,
        }


@dataclass
class UncertaintyRecord:
    """
    Captures known unknowns, incomplete evidence, or disagreements between agents.
    """
    topic: str
    level: str  # LOW, MEDIUM, HIGH, CRITICAL
    reason: str
    recommendation: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "topic": self.topic,
            "level": self.level,
            "reason": self.reason,
            "recommendation": self.recommendation,
        }


@dataclass
class AgentResult:
    """
    Structured outcome returned by a specialized agent.
    """
    agent_name: str
    status: AgentStatus
    summary: str
    data: Dict[str, Any] = field(default_factory=dict)
    evidence_ids: List[str] = field(default_factory=list)
    uncertainties: List[UncertaintyRecord] = field(default_factory=list)
    execution_time_ms: float = 0.0
    source: str = "OFFLINE_HEURISTIC"  # "GEMINI_API" or "OFFLINE_HEURISTIC"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_name": self.agent_name,
            "status": self.status.value if isinstance(self.status, AgentStatus) else str(self.status),
            "summary": self.summary,
            "data": self.data,
            "evidence_ids": self.evidence_ids,
            "uncertainties": [u.to_dict() for u in self.uncertainties],
            "execution_time_ms": round(self.execution_time_ms, 2),
            "source": self.source,
        }


@dataclass
class AgentState:
    """
    Shared blackboard / workspace state managed by the Supervisor Agent.
    Maintains the evidence ledger, uncertainty records, and intermediate agent results.
    """
    session_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    project_root: str = ""
    raw_diff: str = ""
    evidence_ledger: Dict[str, EvidenceItem] = field(default_factory=dict)
    uncertainties: List[UncertaintyRecord] = field(default_factory=list)
    agent_results: Dict[str, AgentResult] = field(default_factory=dict)
    execution_log: List[Dict[str, Any]] = field(default_factory=list)

    def add_evidence(
        self,
        source_type: str,
        location: str,
        snippet: str,
        description: str,
        metadata: Optional[Dict[str, Any]] = None,
        prefix: str = "ev"
    ) -> EvidenceItem:
        ev_id = f"{prefix}_{len(self.evidence_ledger) + 1:03d}"
        item = EvidenceItem(
            id=ev_id,
            source_type=source_type,
            location=location,
            snippet=snippet,
            description=description,
            metadata=metadata or {},
        )
        self.evidence_ledger[ev_id] = item
        return item

    def add_uncertainty(self, topic: str, level: str, reason: str, recommendation: str) -> UncertaintyRecord:
        record = UncertaintyRecord(
            topic=topic,
            level=level,
            reason=reason,
            recommendation=recommendation
        )
        self.uncertainties.append(record)
        return record

    def log_event(self, agent_name: str, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        self.execution_log.append({
            "timestamp": time.time(),
            "agent": agent_name,
            "message": message,
            "details": details or {},
        })

    def get_evidence_list(self) -> List[Dict[str, Any]]:
        return [ev.to_dict() for ev in self.evidence_ledger.values()]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "project_root": self.project_root,
            "evidence_ledger": {k: v.to_dict() for k, v in self.evidence_ledger.items()},
            "uncertainties": [u.to_dict() for u in self.uncertainties],
            "agent_results": {k: v.to_dict() for k, v in self.agent_results.items()},
            "execution_log": self.execution_log,
        }


class BaseAgent(ABC):
    """Abstract base class for all ChangeEcho specialized agents."""

    def __init__(self, name: str, description: str):
        self.name = name
        self.description = description

    @abstractmethod
    def run(self, state: AgentState) -> AgentResult:
        """Executes the agent's distinct responsibility and updates state."""
        pass
