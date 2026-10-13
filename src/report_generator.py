"""
Report Generator module: Generates formatted CLI output, JSON artifacts,
and HTML interactive reports summarizing change impact and detected regressions.
"""
import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from src.change_analyzer import ChangeAnalysisResult
from src.dependency_analyzer import DependencyAnalysisResult
from src.llm_reasoner import LLMReasoningResult
from src.test_runner import ExecutionSummary
from src.test_selector import TestSelectionResult


class ReportGenerator:
    """Produces multi-format impact and regression reports."""

    def __init__(self, output_dir: Optional[str] = None):
        self.output_dir = Path(output_dir) if output_dir else Path.cwd() / "reports"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.console = Console()

    def print_cli_summary(
        self,
        change_res: ChangeAnalysisResult,
        dep_res: DependencyAnalysisResult,
        llm_res: LLMReasoningResult,
        selection_res: TestSelectionResult,
        exec_summary: ExecutionSummary
    ) -> None:
        """Displays a beautiful Rich CLI report in the terminal."""
        self.console.print("\n")
        self.console.print(Panel.fit(
            "[bold cyan]ChangeEcho: Change Impact Analysis & Smart Regression Report[/bold cyan]\n"
            "[dim]Tri-Signal Fusion: Dependency Graph + Execution Traces + GenAI Reasoning[/dim]",
            border_style="cyan"
        ))

        # 1. Change & Semantic Analysis
        mod_funcs = [f.function_name for f in change_res.modified_functions]
        self.console.print(f"[bold yellow]Modified Functions:[/bold yellow] {', '.join(mod_funcs) if mod_funcs else 'None detected'}")
        if change_res.detected_semantic_hints:
            for hint in change_res.detected_semantic_hints:
                self.console.print(f"  [red]• {hint}[/red]")

        # 2. Blast Radius & Downstream Workflows
        affected_callers = [f for f, d in dep_res.affected_functions.items() if d > 0]
        self.console.print(f"[bold magenta]Downstream Affected Workflows:[/bold magenta] {', '.join(affected_callers) if affected_callers else 'None'}")

        # 3. LLM Reasoning Summary
        self.console.print(f"[bold green]LLM Semantic Risk ({llm_res.source}):[/bold green] {llm_res.change_summary}")
        if llm_res.is_boundary_regression:
            self.console.print("  [bold red]⚠️  CRITICAL: Exact boundary regression predicted![/bold red]")

        # 4. Prioritized Test Suite Table
        table = Table(title="Prioritized Minimal Regression Test Suite", show_lines=True)
        table.add_column("Rank", justify="center", style="bold")
        table.add_column("Test Name", style="cyan")
        table.add_column("Total Score", justify="right", style="green")
        table.add_column("Dep Score", justify="right")
        table.add_column("Trace Score", justify="right")
        table.add_column("LLM Score", justify="right")
        table.add_column("Status", justify="center")

        result_lookup = {r.test_name: r for r in exec_summary.results}

        for test in selection_res.selected_tests:
            run_item = result_lookup.get(test.test_name)
            if run_item:
                if run_item.status == "PASSED":
                    status_badge = "[green]PASSED[/green]"
                else:
                    status_badge = "[bold red]FAILED (REGRESSION)[/bold red]"
            else:
                status_badge = "[dim]QUEUED[/dim]"

            table.add_row(
                str(test.rank),
                test.test_name,
                f"{test.total_score:.3f}",
                f"{test.score_dep:.2f}",
                f"{test.score_trace:.2f}",
                f"{test.score_llm:.2f}",
                status_badge
            )

        self.console.print(table)

        # 5. Regression Outcome Summary
        self.console.print(Panel(
            f"[bold]Execution Summary:[/bold]\n"
            f"• Tests Executed: [bold]{exec_summary.total_tests_run}[/bold] (Filtered down from {selection_res.total_candidates} total candidates)\n"
            f"• Real Regressions Detected: [bold red]{len(exec_summary.detected_regressions)}[/bold red]\n"
            f"• Passed Tests: [bold green]{exec_summary.passed_count}[/bold green]\n"
            f"• Total Execution Time: [bold]{exec_summary.total_duration_seconds}s[/bold]\n"
            f"• Detection Efficiency: [bold yellow]{(len(exec_summary.detected_regressions) / max(exec_summary.total_tests_run, 1)):.2f} regressions/test[/bold yellow]",
            title="Outcome & Efficiency",
            border_style="green" if not exec_summary.detected_regressions else "red"
        ))

    def save_json_report(
        self,
        change_res: ChangeAnalysisResult,
        dep_res: DependencyAnalysisResult,
        llm_res: LLMReasoningResult,
        selection_res: TestSelectionResult,
        exec_summary: ExecutionSummary
    ) -> Path:
        """Saves machine-readable report to reports/change_impact_report.json."""
        report_data = {
            "change_analysis": {
                "modified_files": change_res.modified_files,
                "modified_functions": [
                    {
                        "name": f.function_name,
                        "file": f.file_path,
                        "is_boundary_change": f.is_boundary_change,
                        "mutation": f.operator_mutation
                    }
                    for f in change_res.modified_functions
                ],
                "semantic_hints": change_res.detected_semantic_hints
            },
            "dependency_analysis": {
                "affected_functions": dep_res.affected_functions,
                "call_edges": dep_res.call_edges
            },
            "llm_reasoning": {
                "source": llm_res.source,
                "summary": llm_res.change_summary,
                "behavioral_impact": llm_res.behavioral_impact,
                "is_boundary_regression": llm_res.is_boundary_regression,
                "hypotheses": llm_res.hypotheses
            },
            "test_selection": {
                "strategy": selection_res.strategy,
                "total_candidates": selection_res.total_candidates,
                "selected_count": len(selection_res.selected_tests),
                "selection_ratio": selection_res.selection_ratio,
                "selected_tests": [asdict(t) for t in selection_res.selected_tests]
            },
            "execution_summary": {
                "total_run": exec_summary.total_tests_run,
                "passed": exec_summary.passed_count,
                "failed": exec_summary.failed_count,
                "duration_seconds": exec_summary.total_duration_seconds,
                "regressions_detected": [asdict(r) for r in exec_summary.detected_regressions]
            }
        }

        json_path = self.output_dir / "change_impact_report.json"
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(report_data, f, indent=2)
        return json_path

    def save_html_report(
        self,
        change_res: ChangeAnalysisResult,
        dep_res: DependencyAnalysisResult,
        llm_res: LLMReasoningResult,
        selection_res: TestSelectionResult,
        exec_summary: ExecutionSummary
    ) -> Path:
        """Saves a responsive, modern HTML visual report with styling and badges."""
        rows_html = ""
        result_lookup = {r.test_name: r for r in exec_summary.results}

        for test in selection_res.selected_tests:
            run_item = result_lookup.get(test.test_name)
            if run_item and run_item.status == "PASSED":
                badge = '<span class="badge badge-pass">PASSED</span>'
            elif run_item:
                badge = '<span class="badge badge-fail">REGRESSION DETECTED</span>'
            else:
                badge = '<span class="badge badge-queued">QUEUED</span>'

            rows_html += f"""
            <tr>
                <td style="text-align:center; font-weight: bold;">{test.rank}</td>
                <td><code>{test.test_name}</code></td>
                <td><strong style="color: #6366f1;">{test.total_score:.3f}</strong></td>
                <td>{test.score_dep:.2f}</td>
                <td>{test.score_trace:.2f}</td>
                <td>{test.score_llm:.2f}</td>
                <td>{badge}</td>
                <td style="font-size: 0.85em; color: #64748b;">{test.selection_rationale}</td>
            </tr>
            """

        mod_funcs_str = ", ".join([f.function_name for f in change_res.modified_functions]) or "None"
        affected_wf_str = ", ".join([f for f, d in dep_res.affected_functions.items() if d > 0]) or "None"

        html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>ChangeEcho - Impact & Regression Report</title>
    <style>
        :root {{
            --primary: #4f46e5;
            --primary-light: #e0e7ff;
            --success: #10b981;
            --danger: #ef4444;
            --warning: #f59e0b;
            --bg: #0f172a;
            --card-bg: #1e293b;
            --text-main: #f8fafc;
            --text-muted: #94a3b8;
            --border: #334155;
        }}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            background-color: var(--bg);
            color: var(--text-main);
            padding: 30px 20px;
            line-height: 1.6;
        }}
        .container {{ max-width: 1100px; margin: 0 auto; }}
        .header {{
            background: linear-gradient(135deg, #4f46e5 0%, #7c3aed 100%);
            padding: 30px;
            border-radius: 16px;
            box-shadow: 0 10px 25px rgba(79, 70, 229, 0.3);
            margin-bottom: 30px;
        }}
        .header h1 {{ font-size: 2.2rem; margin-bottom: 8px; }}
        .header p {{ color: #e0e7ff; font-size: 1.05rem; }}
        .grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
            gap: 20px;
            margin-bottom: 30px;
        }}
        .card {{
            background: var(--card-bg);
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 20px;
        }}
        .card h2 {{
            font-size: 1.2rem;
            margin-bottom: 15px;
            color: #a5b4fc;
            border-bottom: 1px solid var(--border);
            padding-bottom: 8px;
        }}
        .metric-badge {{
            display: inline-block;
            padding: 4px 10px;
            border-radius: 6px;
            font-weight: 600;
            font-size: 0.9rem;
            margin-top: 5px;
        }}
        .metric-val {{ font-size: 1.8rem; font-weight: 700; color: #38bdf8; }}
        table {{
            width: 100%;
            border-collapse: collapse;
            margin-top: 15px;
            background: var(--card-bg);
            border-radius: 12px;
            overflow: hidden;
            border: 1px solid var(--border);
        }}
        th, td {{ padding: 12px 16px; text-align: left; border-bottom: 1px solid var(--border); }}
        th {{ background: #182234; color: #cbd5e1; font-weight: 600; font-size: 0.9rem; }}
        tr:hover {{ background: rgba(255, 255, 255, 0.02); }}
        .badge {{
            display: inline-block;
            padding: 4px 8px;
            border-radius: 4px;
            font-size: 0.75rem;
            font-weight: 700;
        }}
        .badge-pass {{ background: rgba(16, 185, 129, 0.2); color: #34d399; }}
        .badge-fail {{ background: rgba(239, 68, 68, 0.2); color: #f87171; }}
        .badge-queued {{ background: rgba(148, 163, 184, 0.2); color: #94a3b8; }}
        pre {{
            background: #090d16;
            padding: 12px;
            border-radius: 8px;
            font-size: 0.85rem;
            overflow-x: auto;
            color: #38bdf8;
            border: 1px solid var(--border);
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>ChangeEcho Impact & Regression Report</h1>
            <p>Tri-Signal Fusion: Dependency Graph + Execution Traces + GenAI Reasoning</p>
        </div>

        <div class="grid">
            <div class="card">
                <h2>1. Change Analysis</h2>
                <p><strong>Modified Functions:</strong> <code>{mod_funcs_str}</code></p>
                <p style="margin-top: 10px;"><strong>Downstream Workflows:</strong> <code>{affected_wf_str}</code></p>
                <p style="margin-top: 10px;"><strong>Boundary Change:</strong> 
                    <span style="color: {'#ef4444' if llm_res.is_boundary_regression else '#10b981'}; font-weight: bold;">
                        {'YES (Detected Mutation)' if llm_res.is_boundary_regression else 'No'}
                    </span>
                </p>
            </div>

            <div class="card">
                <h2>2. GenAI Semantic Risk</h2>
                <p><strong>Source:</strong> <code>{llm_res.source}</code></p>
                <p style="margin-top: 8px; color: #cbd5e1;">{llm_res.change_summary}</p>
                <p style="margin-top: 8px; font-size: 0.9em; color: #94a3b8;">{llm_res.behavioral_impact}</p>
            </div>

            <div class="card">
                <h2>3. Test Execution Efficiency</h2>
                <div class="metric-val">{len(exec_summary.detected_regressions)} Regressions</div>
                <p style="color: var(--text-muted);">Detected across {exec_summary.total_tests_run} tests executed (out of {selection_res.total_candidates} total)</p>
                <p style="margin-top: 8px;"><strong>Execution Cost:</strong> {exec_summary.total_duration_seconds}s</p>
            </div>
        </div>

        <div class="card" style="margin-bottom: 30px;">
            <h2>Prioritized Minimal Regression Test Suite</h2>
            <table>
                <thead>
                    <tr>
                        <th>Rank</th>
                        <th>Test Name</th>
                        <th>Total Score</th>
                        <th>Dep</th>
                        <th>Trace</th>
                        <th>LLM</th>
                        <th>Outcome</th>
                        <th>Signal Rationale</th>
                    </tr>
                </thead>
                <tbody>
                    {rows_html}
                </tbody>
            </table>
        </div>
    </div>
</body>
</html>
"""
        html_path = self.output_dir / "change_impact_report.html"
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(html_content)
        return html_path
