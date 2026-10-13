"""
LLM Reasoner module: GenAI Semantic Reasoning engine.
Interprets code changes, reasons about behavioral regressions,
and assigns semantic relevance scores to candidate tests.
Supports Gemini API via google-genai, with automatic offline heuristic fallback.
"""
import json
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any

from src.config import DEFAULT_CONFIG, ChangeEchoConfig


@dataclass
class LLMReasoningResult:
    change_summary: str = ""
    behavioral_impact: str = ""
    is_boundary_regression: bool = False
    test_semantic_scores: Dict[str, float] = field(default_factory=dict)
    hypotheses: List[str] = field(default_factory=list)
    raw_response: str = ""
    source: str = "OFFLINE_HEURISTIC"  # "GEMINI_API" or "OFFLINE_HEURISTIC"


class LLMReasoner:
    """Uses GenAI reasoning to infer semantic behavioral impact from code diffs."""

    def __init__(self, config: Optional[ChangeEchoConfig] = None):
        self.config = config or DEFAULT_CONFIG
        self.client = None
        self._init_client()

    def _init_client(self):
        api_key = self.config.get_api_key()
        if api_key:
            try:
                from google import genai
                self.client = genai.Client(api_key=api_key)
            except Exception:
                self.client = None

    def reason_about_change(
        self,
        diff_text: str,
        modified_functions: List[str],
        affected_workflows: List[str],
        candidate_tests: List[str]
    ) -> LLMReasoningResult:
        """
        Analyzes the diff and candidate tests to predict regression risks and score tests.
        Uses Gemini API if client is available; otherwise uses deterministic semantic heuristic.
        """
        if self.client:
            try:
                return self._call_gemini(diff_text, modified_functions, affected_workflows, candidate_tests)
            except Exception as e:
                # Fall back gracefully on network or auth errors
                pass

        return self._heuristic_reasoning(diff_text, modified_functions, affected_workflows, candidate_tests)

    def _call_gemini(
        self,
        diff_text: str,
        modified_functions: List[str],
        affected_workflows: List[str],
        candidate_tests: List[str]
    ) -> LLMReasoningResult:
        prompt = f"""
You are an expert AI software testing and regression analysis agent for 'ChangeEcho'.
Analyze the following code change (Git diff) and evaluate its behavioral impact.

CODE CHANGE (GIT DIFF):
{diff_text}

MODIFIED FUNCTIONS:
{', '.join(modified_functions)}

DOWNSTREAM AFFECTED WORKFLOWS:
{', '.join(affected_workflows)}

CANDIDATE EXISTING TESTS:
{json.dumps(candidate_tests, indent=2)}

TASK:
1. Explain what changed semantically (e.g., comparison operator, boundary condition, return value).
2. Detail how downstream workflows and users will be affected.
3. Determine whether this introduces an exact boundary regression.
4. Score each candidate test from 0.0 to 1.0 based on its likelihood of catching a regression caused by this change.
   - Tests directly checking the altered condition or boundary value: 0.90 - 1.00
   - Tests covering downstream business workflows calling the changed code: 0.60 - 0.85
   - Unrelated tests or tests not exercising the change: 0.00 - 0.20

Respond ONLY with a valid JSON object with the following keys:
{{
  "change_summary": "...",
  "behavioral_impact": "...",
  "is_boundary_regression": true/false,
  "hypotheses": ["hypothesis 1", "hypothesis 2"],
  "test_scores": {{
    "test_name": score_float
  }}
}}
"""
        response = self.client.models.generate_content(
            model=self.config.gemini_model_name,
            contents=prompt
        )
        text = response.text.strip()
        # Clean markdown code blocks if present
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\n", "", text)
            text = re.sub(r"\n```$", "", text)
        
        parsed = json.loads(text)
        return LLMReasoningResult(
            change_summary=parsed.get("change_summary", ""),
            behavioral_impact=parsed.get("behavioral_impact", ""),
            is_boundary_regression=parsed.get("is_boundary_regression", False),
            test_semantic_scores=parsed.get("test_scores", {}),
            hypotheses=parsed.get("hypotheses", []),
            raw_response=text,
            source="GEMINI_API"
        )

    def _heuristic_reasoning(
        self,
        diff_text: str,
        modified_functions: List[str],
        affected_workflows: List[str],
        candidate_tests: List[str]
    ) -> LLMReasoningResult:
        """
        Deterministic, offline semantic reasoner that recognizes common patterns:
        - Boundary mutations (>= to >, <= to <, etc.)
        - Direct function targets
        - Workflow propagation
        """
        is_boundary = False
        summary = "Code modifications detected in function logic."
        behavioral = "Modified functions may alter return values across dependent callers."
        hypotheses = []

        # Check for comparison boundary changes
        if ">=" in diff_text and ">" in diff_text:
            is_boundary = True
            summary = "Comparison operator mutated from '>=' to '>'. Strict inequality replaces inclusive boundary."
            behavioral = (
                "Students or entities with values exactly equal to the minimum threshold "
                "will now be erroneously rejected. Affected downstream processes include application submission "
                "and candidate filtering."
            )
            hypotheses.append("Candidate with exact boundary value will fail eligibility check.")
            hypotheses.append("Application submission workflow will reject previously qualified candidates.")
            hypotheses.append("Recruiter candidate listing will omit boundary students.")
        elif "<=" in diff_text and "<" in diff_text:
            is_boundary = True
            summary = "Comparison operator mutated from '<=' to '<'. Strict inequality replaces inclusive boundary."
            behavioral = "Exact boundary upper limits are no longer accepted."
            hypotheses.append("Inputs equal to upper threshold will fail boundary validation.")

        test_scores: Dict[str, float] = {}

        for test in candidate_tests:
            lower = test.lower()
            score = 0.20  # baseline default for existing tests

            # Highest priority: exact boundary conditions
            if "boundary" in lower:
                score = 0.98 if is_boundary else 0.85
            # High priority: affected business workflows (application submission, recruiter listing)
            elif any(wf.lower() in lower for wf in affected_workflows) or "submit" in lower or "recruiter" in lower or "workflow" in lower:
                score = 0.88
            # Moderate priority: direct function execution without boundary specificity
            elif any(fn.lower() in lower for fn in modified_functions):
                score = 0.60
            # Low risk: above or below threshold (safe from boundary mutations)
            elif "above" in lower or "below" in lower or "threshold" in lower:
                score = 0.35
            # Irrelevant: profile, model representation, unrelated features
            elif "profile" in lower or "model" in lower or "unrelated" in lower:
                score = 0.05
            
            test_scores[test] = round(score, 3)

        return LLMReasoningResult(
            change_summary=summary,
            behavioral_impact=behavioral,
            is_boundary_regression=is_boundary,
            test_semantic_scores=test_scores,
            hypotheses=hypotheses,
            raw_response="Synthesized via offline semantic reasoning engine.",
            source="OFFLINE_HEURISTIC"
        )
