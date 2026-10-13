# ChangeEcho: GenAI Change Impact Analysis & Smart Regression Testing

**ChangeEcho** is a Generative AI-powered regression testing and change impact analysis platform. It predicts the hidden ripple effects of code modifications across interconnected software systems and selects a minimal, prioritized regression test suite by unifying three signals:
1. **Software Dependency Graphs (Static Analysis):** Traces caller-callee chains and AST blast radius.
2. **Execution Traces (Dynamic Analysis):** Maps runtime test executions to exercised functions.
3. **GenAI Semantic Reasoning (LLM Analysis):** Evaluates Git diffs to detect boundary mutations, edge cases, and workflow risks.

---

## 🎯 Short Problem Statement

> **"In interconnected software systems, changing even a single line of code can trigger hidden regression bugs across multiple features. Running all tests is too slow and expensive, while testing only the modified function misses downstream failures."**

### The Core Idea:
$$\text{ChangeEcho} = \text{Change Impact Analysis} + \text{GenAI Reasoning} + \text{Smart Regression Testing}$$

It answers three critical engineering questions:
1. **What did the developer change?** (Git diff + AST parser)
2. **Which other functions and user workflows could be affected?** (Call graph + runtime traces)
3. **What is the smallest, most useful set of tests to run first?** (Tri-signal fusion prioritizer)

---

## 🏗️ Architecture & Tri-Signal Fusion

```
      +--------------------+      +--------------------+      +--------------------+
      |  Dependency Graph  |      |  Execution Traces  |      |   GenAI Reasoning  |
      | (Static AST/Graph) |      | (Runtime Tracer)   |      |  (Gemini / LLM)    |
      +---------+----------+      +---------+----------+      +---------+----------+
                |                           |                           |
                | [Graph Proximity]         | [Execution Hits]          | [Semantic Risk]
                v                           v                           v
              +-----------------------------------------------------------+
              |           ChangeEcho Tri-Signal Fusion Engine             |
              |   Score = w_dep * S_dep + w_trace * S_trace + w_llm * S_llm |
              +-----------------------------+-----------------------------+
                                            |
                                            v
                            +-------------------------------+
                            | Minimal Prioritized Test Suite|
                            +---------------+---------------+
                                            |
                                            v
                            +-------------------------------+
                            |   Pytest Runner & Reporter    |
                            | (CLI, JSON, Interactive HTML) |
                            +-------------------------------+
```

---

## 📁 Repository Structure

```
ChangeEcho/
├── src/
│   ├── change_analyzer.py         # Git diff parser & AST operator mutation detector
│   ├── dependency_analyzer.py     # Static AST call-graph generator (NetworkX)
│   ├── trace_analyzer.py          # Dynamic runtime test tracer (sys.settrace)
│   ├── llm_reasoner.py            # GenAI semantic reasoner (Gemini + offline fallback)
│   ├── test_selector.py           # Tri-signal fusion engine & baseline selectors
│   ├── test_runner.py             # Isolated Pytest executor & regression detector
│   ├── report_generator.py        # CLI tables, JSON artifacts, and responsive HTML report
│   ├── evaluator.py               # Comparative benchmark evaluator
│   └── config.py                  # Signal weights and selection thresholds
├── examples/
│   └── placement_portal/          # Canonical benchmark project from specification
│       ├── models.py              # Student, Company, Application models
│       ├── eligibility.py         # is_eligible() with seeded boundary regression
│       ├── workflows.py           # submit_application(), get_eligible_students()
│       └── tests/test_placement.py# Unit, boundary, workflow, and unrelated tests
├── tests/
│   └── test_changeecho.py         # Unit tests verifying ChangeEcho modules
├── dashboard/
│   └── app.py                     # Interactive Streamlit dashboard
├── reports/                       # Generated HTML and JSON impact reports
├── main.py                        # Unified CLI entry point
├── pytest.ini
└── requirements.txt
```

---

## 🚀 Quick Start Guide

### 1. Setup Virtual Environment & Dependencies
```powershell
# Create virtual environment
python -m venv .venv
.venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Run ChangeEcho Demonstration (CLI)
Apply the canonical boundary mutation (`>=` to `>`) and run the full pipeline:
```powershell
python main.py --mutate --evaluate --budget 3
```

To revert back to clean baseline:
```powershell
python main.py --revert
```

### 3. Launch Interactive Web Dashboard
```powershell
streamlit run dashboard/app.py
```
Open `http://localhost:8501` to view the interactive call graph, Git diff, trace matrix, live regression runner, and visual benchmark charts.

---

## 📊 Comparative Evaluation Results

Evaluation on the Placement Portal Benchmark (Boundary Mutation: `>=` $\rightarrow$ `>`):

| Approach | Tests Executed | Regressions Caught | Detection Rate (%) | Efficiency (Regr / Test) | Execution Cost |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Baseline A** (Dependency-Only) | 3 | 1 | 33.3% | 0.333 | 2.1s |
| **Baseline B** (LLM-Only) | 3 | 3 | 100.0% | 1.000 | 2.0s |
| **ChangeEcho** (Tri-Signal Fusion) ⭐ | **3** | **3** | **100.0%** | **1.000** | **1.5s** |

> **Key Finding:** Under constrained test budgets, ChangeEcho achieves **+200% higher detection efficiency** over conventional dependency-based selection because it prioritizes tests targeting the precise semantic boundary mutation and affected workflows, rather than executing arbitrary passing tests that happen to be structurally adjacent.
