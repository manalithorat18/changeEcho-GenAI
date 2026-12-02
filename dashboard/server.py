"""
FastAPI Server for ChangeEcho Modern Web Interface.
Exposes clean REST APIs for change impact analysis, test selection,
live pytest execution, and comparative benchmarking.
Serves the modern Single-Page Application (SPA).
"""
import inspect
import hmac
import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Any
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from dashboard.auth import (
    SESSION_COOKIE_NAME,
    AccountAlreadyExists,
    authenticate,
    get_user_for_session,
    register,
    revoke_session,
)
from dashboard.project_api import router as project_router

# Ensure repository root is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from src.agents import ChangeEchoSupervisor
from src.change_analyzer import ChangeAnalyzer
from src.config import DEFAULT_CONFIG, ChangeEchoConfig
from src.dependency_analyzer import DependencyAnalyzer
from src.evaluator import Evaluator
from src.llm_reasoner import LLMReasoner
from src.test_runner import TestRunner
from src.test_selector import TestSelector
from src.trace_analyzer import ExecutionTracer

ELIGIBILITY_FILE = REPO_ROOT / "examples" / "placement_portal" / "eligibility.py"
WEB_DIR = Path(__file__).resolve().parent / "web"

app = FastAPI(title="ChangeEcho API", version="1.0.0")
app.include_router(project_router)


class AuthRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)
    remember: bool = False
    invite_code: str = Field(default="", max_length=128)


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)
    remember: bool = False


def _set_session_cookie(response, token: str, lifetime: int, request: Request) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=lifetime,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path="/",
    )


@app.middleware("http")
async def require_authenticated_session(request: Request, call_next):
    path = request.url.path
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        origin = request.headers.get("origin")
        expected_origin = str(request.base_url).rstrip("/")
        if origin and origin.rstrip("/") != expected_origin:
            return JSONResponse({"detail": "Cross-origin requests are not allowed."}, status_code=403)

    public_paths = {
        "/login",
        "/api/auth/signup",
        "/api/auth/login",
        "/api/auth/me",
    }
    should_resolve_session = (
        path not in {"/login", "/api/auth/signup", "/api/auth/login"}
        and not path.startswith("/static/")
    )
    user = get_user_for_session(request.cookies.get(SESSION_COOKIE_NAME)) if should_resolve_session else None
    request.state.user = user
    if path not in public_paths and not path.startswith("/static/") and user is None:
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Sign in to access this resource."}, status_code=401)
        next_path = f"{request.url.path}?{request.url.query}" if request.url.query else request.url.path
        return RedirectResponse(f"/login?next={quote(next_path, safe='')}", status_code=303)
    return await call_next(request)


@app.post("/api/auth/signup")
def signup(request: AuthRequest, http_request: Request):
    allowed_emails = {
        email.strip().lower()
        for email in os.environ.get("CHANGEECHO_ALLOWED_SIGNUP_EMAILS", "").split(",")
        if email.strip()
    }
    configured_invite_code = os.environ.get("CHANGEECHO_SIGNUP_INVITE_CODE", "")
    if allowed_emails or configured_invite_code:
        if (
            not configured_invite_code
            or not hmac.compare_digest(request.invite_code, configured_invite_code)
            or (allowed_emails and request.email.strip().lower() not in allowed_emails)
        ):
            raise HTTPException(status_code=403, detail="Registration is not available with these details.")

    try:
        user, token, lifetime = register(request.email, request.password, request.remember)
    except AccountAlreadyExists as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    response = JSONResponse({"user": user})
    _set_session_cookie(response, token, lifetime, http_request)
    return response


@app.post("/api/auth/login")
def login(request: LoginRequest, http_request: Request):
    try:
        authenticated = authenticate(request.email, request.password, request.remember)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if authenticated is None:
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    user, token, lifetime = authenticated
    response = JSONResponse({"user": user})
    _set_session_cookie(response, token, lifetime, http_request)
    return response


@app.get("/api/auth/me")
def current_user(request: Request):
    user = request.state.user
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to access this resource.")
    return {"user": user}


@app.post("/api/auth/logout")
def logout(request: Request):
    revoke_session(request.cookies.get(SESSION_COOKIE_NAME))
    response = JSONResponse({"ok": True})
    response.delete_cookie(SESSION_COOKIE_NAME, path="/", httponly=True, samesite="lax")
    return response


def get_current_code() -> str:
    with open(ELIGIBILITY_FILE, "r", encoding="utf-8") as f:
        return f.read()


def save_code_to_disk(new_code: str):
    with open(ELIGIBILITY_FILE, "w", encoding="utf-8") as f:
        f.write(new_code)


def discover_tests_and_traces():
    tracer = ExecutionTracer(target_module_prefix="examples")
    from examples.placement_portal.tests import test_placement
    import examples.placement_portal.models as models

    tech_corp = models.Company(id="COMP_01", name="TechCorp", min_cgpa=7.5)
    test_funcs = [
        name for name, obj in inspect.getmembers(test_placement, inspect.isfunction)
        if name.startswith("test_")
    ]

    for name in test_funcs:
        func = getattr(test_placement, name)
        sig = inspect.signature(func)
        if "tech_corp" in sig.parameters:
            tracer.trace_test_function(name, func, tech_corp=tech_corp)
        else:
            tracer.trace_test_function(name, func)

    return test_funcs, tracer


# Pydantic Request Models
class CodeSaveRequest(BaseModel):
    code: str


class AnalyzeRequest(BaseModel):
    budget: int = 3
    w_dep: float = 0.30
    w_trace: float = 0.35
    w_llm: float = 0.35
    custom_diff: Optional[str] = None


class RunTestsRequest(BaseModel):
    test_names: List[str]


class EvaluateRequest(BaseModel):
    budget: int = 3
    w_dep: float = 0.30
    w_trace: float = 0.35
    w_llm: float = 0.35
    known_regression_tests: List[str] = Field(default_factory=list, max_length=100)


@app.get("/api/status")
def get_status():
    code = get_current_code()
    is_mutated = "return student.cgpa > company.min_cgpa" in code
    change_analyzer = ChangeAnalyzer(repo_root=str(REPO_ROOT))
    git_diff = change_analyzer.get_git_diff(path_filter="examples/placement_portal")

    if not git_diff.strip() and is_mutated:
        git_diff = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa"""

    candidate_tests, _ = discover_tests_and_traces()

    return {
        "is_mutated": is_mutated,
        "current_code": code,
        "git_diff": git_diff,
        "has_active_diff": bool(git_diff.strip()),
        "total_candidate_tests": len(candidate_tests),
        "candidate_tests": candidate_tests,
    }


@app.post("/api/mutate")
def apply_mutation():
    code = get_current_code()
    if "return student.cgpa >= company.min_cgpa" in code:
        code = code.replace(
            "return student.cgpa >= company.min_cgpa",
            "return student.cgpa > company.min_cgpa"
        )
        save_code_to_disk(code)
    return get_status()


@app.post("/api/revert")
def revert_mutation():
    code = get_current_code()
    if "return student.cgpa > company.min_cgpa" in code:
        code = code.replace(
            "return student.cgpa > company.min_cgpa",
            "return student.cgpa >= company.min_cgpa"
        )
        save_code_to_disk(code)
    return get_status()


@app.post("/api/save-code")
def save_code(req: CodeSaveRequest):
    save_code_to_disk(req.code)
    return get_status()


@app.post("/api/analyze")
def run_analysis(req: AnalyzeRequest):
    status = get_status()
    raw_diff = req.custom_diff or status["git_diff"]

    if not raw_diff.strip():
        raw_diff = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa"""

    # Multi-Agent Orchestration (Supervisor + Change Understanding Agent)
    supervisor = ChangeEchoSupervisor()
    agent_state, supervisor_summary = supervisor.analyze_change(diff_text=raw_diff, project_root=str(REPO_ROOT))

    # 1. Change Analysis
    change_analyzer = ChangeAnalyzer(repo_root=str(REPO_ROOT))
    change_res = change_analyzer.parse_diff(raw_diff)
    mod_funcs = [f.function_name for f in change_res.modified_functions] or ["is_eligible"]

    # 2. Dependency Analysis
    dep_analyzer = DependencyAnalyzer(root_dir=str(REPO_ROOT / "examples" / "placement_portal"))
    dep_analyzer.build_call_graph()
    dep_res = dep_analyzer.compute_impact(mod_funcs)
    affected_callers = [f for f, d in dep_res.affected_functions.items() if d > 0]

    # 3. Dynamic Execution Trace
    candidate_tests, tracer = discover_tests_and_traces()
    test_dep_scores = {}
    for test in candidate_tests:
        called_fns = tracer.matrix.test_traces.get(test, set())
        max_dep = max([dep_res.dependency_scores.get(fn, 0.0) for fn in called_fns] or [0.0])
        test_dep_scores[test] = round(max_dep, 3)

    trace_scores = tracer.compute_trace_scores(mod_funcs, dep_res.affected_functions)

    # 4. GenAI Semantic Reasoning
    reasoner = LLMReasoner()
    llm_res = reasoner.reason_about_change(
        diff_text=raw_diff,
        modified_functions=mod_funcs,
        affected_workflows=affected_callers,
        candidate_tests=candidate_tests
    )

    # 5. Tri-Signal Prioritization
    cfg = ChangeEchoConfig(
        weight_dependency=req.w_dep,
        weight_trace=req.w_trace,
        weight_llm=req.w_llm,
        max_test_suite_size=req.budget
    )
    selector = TestSelector(config=cfg)
    selection_res = selector.fuse_and_select(
        candidate_tests=candidate_tests,
        dep_scores=test_dep_scores,
        trace_scores=trace_scores,
        llm_scores=llm_res.test_semantic_scores,
        strategy="CHANGEECHO_TRI_SIGNAL",
        budget_limit=req.budget
    )

    # Serialize trace matrix
    trace_matrix_serializable = {
        test: list(tracer.matrix.test_traces.get(test, []))
        for test in candidate_tests
    }

    return {
        "raw_diff": raw_diff,
        "modified_functions": mod_funcs,
        "semantic_hints": change_res.detected_semantic_hints,
        "dependency_graph": {
            "all_nodes": dep_res.all_nodes,
            "call_edges": dep_res.call_edges,
            "affected_callers": affected_callers,
            "affected_functions": dep_res.affected_functions,
            "dep_scores": test_dep_scores
        },
        "execution_traces": {
            "test_traces": trace_matrix_serializable,
            "trace_scores": trace_scores
        },
        "llm_reasoning": {
            "source": llm_res.source,
            "change_summary": llm_res.change_summary,
            "behavioral_impact": llm_res.behavioral_impact,
            "is_boundary_regression": llm_res.is_boundary_regression,
            "hypotheses": llm_res.hypotheses,
            "test_scores": llm_res.test_semantic_scores
        },
        "test_selection": {
            "selected_tests": [
                {
                    "rank": t.rank,
                    "test_name": t.test_name,
                    "total_score": t.total_score,
                    "score_dep": t.score_dep,
                    "score_trace": t.score_trace,
                    "score_llm": t.score_llm,
                    "rationale": t.selection_rationale
                }
                for t in selection_res.selected_tests
            ],
            "total_candidates": len(candidate_tests),
            "selected_count": len(selection_res.selected_tests),
            "budget": req.budget
        },
        "multi_agent_analysis": supervisor_summary.to_dict()
    }


@app.post("/api/run-tests")
def run_tests(req: RunTestsRequest):
    runner = TestRunner(repo_root=str(REPO_ROOT))
    test_file_path = "examples/placement_portal/tests/test_placement.py"
    summary = runner.run_selected_tests(req.test_names, test_file_path)

    results_data = []
    for r in summary.results:
        results_data.append({
            "test_name": r.test_name,
            "status": r.status,
            "duration": r.duration_seconds,
            "error_message": r.error_message,
            "is_regression": r.is_regression
        })

    efficiency = round(len(summary.detected_regressions) / max(summary.total_tests_run, 1), 3)

    return {
        "total_run": summary.total_tests_run,
        "passed": summary.passed_count,
        "failed": summary.failed_count,
        "regressions_count": len(summary.detected_regressions),
        "total_duration": summary.total_duration_seconds,
        "detection_efficiency": efficiency,
        "results": results_data
    }


@app.post("/api/evaluate")
def run_evaluation(req: EvaluateRequest):
    status = get_status()
    raw_diff = status["git_diff"]

    if not raw_diff.strip():
        raw_diff = """diff --git a/examples/placement_portal/eligibility.py b/examples/placement_portal/eligibility.py
--- a/examples/placement_portal/eligibility.py
+++ b/examples/placement_portal/eligibility.py
@@ -12,1 +12,1 @@
-    return student.cgpa >= company.min_cgpa
+    return student.cgpa > company.min_cgpa"""

    change_analyzer = ChangeAnalyzer(repo_root=str(REPO_ROOT))
    change_res = change_analyzer.parse_diff(raw_diff)
    mod_funcs = [f.function_name for f in change_res.modified_functions] or ["is_eligible"]

    dep_analyzer = DependencyAnalyzer(root_dir=str(REPO_ROOT / "examples" / "placement_portal"))
    dep_analyzer.build_call_graph()
    dep_res = dep_analyzer.compute_impact(mod_funcs)
    affected_callers = [f for f, d in dep_res.affected_functions.items() if d > 0]

    candidate_tests, tracer = discover_tests_and_traces()
    test_dep_scores = {}
    for test in candidate_tests:
        called_fns = tracer.matrix.test_traces.get(test, set())
        max_dep = max([dep_res.dependency_scores.get(fn, 0.0) for fn in called_fns] or [0.0])
        test_dep_scores[test] = round(max_dep, 3)

    trace_scores = tracer.compute_trace_scores(mod_funcs, dep_res.affected_functions)

    reasoner = LLMReasoner()
    llm_res = reasoner.reason_about_change(
        diff_text=raw_diff,
        modified_functions=mod_funcs,
        affected_workflows=affected_callers,
        candidate_tests=candidate_tests
    )

    runner = TestRunner(repo_root=str(REPO_ROOT))
    cfg = ChangeEchoConfig(
        weight_dependency=req.w_dep,
        weight_trace=req.w_trace,
        weight_llm=req.w_llm,
        max_test_suite_size=req.budget
    )
    selector = TestSelector(config=cfg)
    evaluator = Evaluator(test_runner=runner, test_selector=selector)

    test_file_path = "examples/placement_portal/tests/test_placement.py"
    unknown_regressions = set(req.known_regression_tests).difference(candidate_tests)
    if unknown_regressions:
        raise HTTPException(
            status_code=422,
            detail="Unknown regression test names: " + ", ".join(sorted(unknown_regressions)[:10]),
        )
    report = evaluator.run_comparative_experiment(
        candidate_tests=candidate_tests,
        dep_scores=test_dep_scores,
        trace_scores=trace_scores,
        llm_scores=llm_res.test_semantic_scores,
        test_file_path=test_file_path,
        known_regression_tests=set(req.known_regression_tests),
        budget_limit=req.budget
    )

    approaches_list = []
    for name, m in report.approaches.items():
        approaches_list.append({
            "name": name,
            "tests_executed": m.tests_executed,
            "observed_failure_count": m.observed_failure_count,
            "regressions_detected": m.regressions_detected,
            "detection_rate_pct": m.detection_rate_pct,
            "detection_efficiency": m.detection_efficiency,
            "duration": m.execution_time_seconds,
            "is_proposed": "ChangeEcho" in name
        })

    return {
        "winner": report.winner_approach,
        "ground_truth_available": report.ground_truth_available,
        "efficiency_gain_over_a_pct": report.efficiency_gain_over_baseline_a_pct,
        "efficiency_gain_over_b_pct": report.efficiency_gain_over_baseline_b_pct,
        "approaches": approaches_list
    }


# Static Files & SPA Routing
if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
def serve_index():
    index_file = WEB_DIR / "intake.html"
    if index_file.exists():
        return FileResponse(index_file)
    return {"message": "ChangeEcho API Running. Build frontend in dashboard/web/."}


@app.get("/login")
def serve_login():
    login_file = WEB_DIR / "login.html"
    if login_file.exists():
        return FileResponse(login_file)
    raise HTTPException(status_code=404, detail="The login page is unavailable.")


@app.get("/report")
def serve_report():
    report_file = WEB_DIR / "report.html"
    if report_file.exists():
        return FileResponse(report_file)
    raise HTTPException(status_code=404, detail="The analysis report page is unavailable.")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("dashboard.server:app", host="127.0.0.1", port=8000, reload=True)
