/**
 * ChangeEcho Modern Frontend SPA Application Logic
 */

document.addEventListener("DOMContentLoaded", () => {
    // Application State
    const appState = {
        status: null,
        analysis: null,
        testRun: null,
        benchmark: null,
        inputMode: "preset"
    };

    // DOM Elements
    const stateCard = document.getElementById("codeStateCard");
    const statePill = document.getElementById("statePill");
    const stateText = document.getElementById("stateText");
    const btnMutate = document.getElementById("btnMutate");
    const btnRevert = document.getElementById("btnRevert");
    const btnRunAnalyze = document.getElementById("btnRunAnalyze");
    const btnRunTests = document.getElementById("btnRunTests");
    const btnRunBenchmark = document.getElementById("btnRunBenchmark");
    const btnSaveCode = document.getElementById("btnSaveCode");

    const sourceCodeBlock = document.getElementById("sourceCodeBlock");
    const gitDiffBlock = document.getElementById("gitDiffBlock");
    const diffStats = document.getElementById("diffStats");
    const diffAlertBadge = document.getElementById("diffAlertBadge");
    const topStatusIndicator = document.getElementById("topStatusIndicator");

    const codeDisplayWrapper = document.getElementById("codeDisplayWrapper");
    const codeEditorArea = document.getElementById("codeEditorArea");
    const customDiffContainer = document.getElementById("customDiffContainer");
    const customDiffInput = document.getElementById("customDiffInput");

    // Sliders
    const sliderBudget = document.getElementById("sliderBudget");
    const sliderWDep = document.getElementById("sliderWDep");
    const sliderWTrace = document.getElementById("sliderWTrace");
    const sliderWLlm = document.getElementById("sliderWLlm");

    const budgetVal = document.getElementById("budgetVal");
    const wDepVal = document.getElementById("wDepVal");
    const wTraceVal = document.getElementById("wTraceVal");
    const wLlmVal = document.getElementById("wLlmVal");

    // Signal Elements
    const sig1Target = document.getElementById("sig1Target");
    const sig1AffectedList = document.getElementById("sig1AffectedList");
    const sig2TestCount = document.getElementById("sig2TestCount");
    const traceMatrixBody = document.getElementById("traceMatrixBody");
    const sig3Source = document.getElementById("sig3Source");
    const sig3Summary = document.getElementById("sig3Summary");
    const sig3HypothesesList = document.getElementById("sig3HypothesesList");
    const boundaryAlertCard = document.getElementById("boundaryAlertCard");

    // Suite Elements
    const testQueueBody = document.getElementById("testQueueBody");
    const metricSelectedCount = document.getElementById("metricSelectedCount");
    const metricCandidates = document.getElementById("metricCandidates");
    const metricRegressionsCount = document.getElementById("metricRegressionsCount");
    const metricRegressionRate = document.getElementById("metricRegressionRate");
    const metricEfficiency = document.getElementById("metricEfficiency");
    const metricDuration = document.getElementById("metricDuration");
    const failureLogsSection = document.getElementById("failureLogsSection");
    const failureCardsList = document.getElementById("failureCardsList");

    // Benchmark Elements
    const benchmarkBody = document.getElementById("benchmarkBody");
    const chartBarsContainer = document.getElementById("chartBarsContainer");
    const winTitle = document.getElementById("winTitle");
    const winDesc = document.getElementById("winDesc");

    // Slider Listeners
    sliderBudget.addEventListener("input", (e) => budgetVal.innerText = `${e.target.value} tests`);
    sliderWDep.addEventListener("input", (e) => wDepVal.innerText = parseFloat(e.target.value).toFixed(2));
    sliderWTrace.addEventListener("input", (e) => wTraceVal.innerText = parseFloat(e.target.value).toFixed(2));
    sliderWLlm.addEventListener("input", (e) => wLlmVal.innerText = parseFloat(e.target.value).toFixed(2));

    // Tab Switching
    document.querySelectorAll(".tab-btn").forEach(btn => {
        btn.addEventListener("click", () => {
            document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
            document.querySelectorAll(".tab-pane").forEach(p => p.classList.remove("active"));

            btn.classList.add("active");
            const targetPane = document.getElementById(btn.dataset.tab);
            if (targetPane) targetPane.classList.add("active");
        });
    });

    // Input Mode Radios
    document.querySelectorAll("input[name='inputMode']").forEach(radio => {
        radio.addEventListener("change", (e) => {
            appState.inputMode = e.target.value;
            if (appState.inputMode === "editor") {
                codeDisplayWrapper.classList.add("hidden");
                codeEditorArea.classList.remove("hidden");
                codeEditorArea.value = appState.status?.current_code || "";
                btnSaveCode.classList.remove("hidden");
                customDiffContainer.classList.add("hidden");
            } else if (appState.inputMode === "diff") {
                codeDisplayWrapper.classList.remove("hidden");
                codeEditorArea.classList.add("hidden");
                btnSaveCode.classList.add("hidden");
                customDiffContainer.classList.remove("hidden");
            } else {
                codeDisplayWrapper.classList.remove("hidden");
                codeEditorArea.classList.add("hidden");
                btnSaveCode.classList.add("hidden");
                customDiffContainer.classList.add("hidden");
            }
        });
    });

    // API Calls
    async function fetchStatus() {
        try {
            const res = await fetch("/api/status");
            const data = await res.json();
            appState.status = data;
            renderStatus(data);
        } catch (err) {
            console.error("Failed to fetch status:", err);
        }
    }

    function renderStatus(data) {
        // State pill
        if (data.is_mutated) {
            statePill.className = "state-pill mutated";
            stateText.innerText = "MUTATED ('>' Buggy)";
            diffAlertBadge.className = "badge badge-mutated";
            diffAlertBadge.innerText = "Regression Mutation Active";
            topStatusIndicator.innerText = "Code Modified (Buggy)";
        } else {
            statePill.className = "state-pill";
            stateText.innerText = "BASELINE ('>=' Clean)";
            diffAlertBadge.className = "badge badge-clean";
            diffAlertBadge.innerText = "Clean Baseline";
            topStatusIndicator.innerText = "Clean Baseline";
        }

        // Source Code Display
        sourceCodeBlock.innerText = data.current_code || "";
        codeEditorArea.value = data.current_code || "";

        // Diff Display
        if (data.has_active_diff) {
            gitDiffBlock.innerText = data.git_diff;
            diffStats.innerText = "Mutated operator detected (>= -> >)";
        } else {
            gitDiffBlock.innerText = "No uncommitted changes detected. Codebase matches clean baseline.";
            diffStats.innerText = "0 additions, 0 deletions";
        }
    }

    async function applyMutation() {
        try {
            btnMutate.disabled = true;
            const res = await fetch("/api/mutate", { method: "POST" });
            const data = await res.json();
            appState.status = data;
            renderStatus(data);
            await runAnalysis();
            await executeTests();
        } finally {
            btnMutate.disabled = false;
        }
    }

    async function revertMutation() {
        try {
            btnRevert.disabled = true;
            const res = await fetch("/api/revert", { method: "POST" });
            const data = await res.json();
            appState.status = data;
            renderStatus(data);
            await runAnalysis();
            await executeTests();
        } finally {
            btnRevert.disabled = false;
        }
    }

    async function saveCustomCode() {
        const newCode = codeEditorArea.value;
        try {
            btnSaveCode.innerText = "Saving...";
            const res = await fetch("/api/save-code", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ code: newCode })
            });
            const data = await res.json();
            appState.status = data;
            renderStatus(data);
            await runAnalysis();
        } finally {
            btnSaveCode.innerText = "💾 Save & Re-analyze";
        }
    }

    async function runAnalysis() {
        try {
            btnRunAnalyze.innerText = "Analyzing Signals...";
            btnRunAnalyze.disabled = true;

            const payload = {
                budget: parseInt(sliderBudget.value),
                w_dep: parseFloat(sliderWDep.value),
                w_trace: parseFloat(sliderWTrace.value),
                w_llm: parseFloat(sliderWLlm.value),
                custom_diff: appState.inputMode === "diff" ? customDiffInput.value : null
            };

            const res = await fetch("/api/analyze", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
            const data = await res.json();
            appState.analysis = data;
            renderAnalysis(data);
        } finally {
            btnRunAnalyze.innerText = "🚀 Run Tri-Signal Analysis";
            btnRunAnalyze.disabled = false;
        }
    }

    function renderAnalysis(data) {
        // Signal 1
        sig1Target.innerText = `${data.modified_functions.join(", ")}()`;
        sig1AffectedList.innerHTML = "";
        const affected = data.dependency_graph.affected_callers || [];
        if (affected.length === 0) {
            sig1AffectedList.innerHTML = "<li>No downstream callers affected</li>";
        } else {
            affected.forEach(fn => {
                const li = document.createElement("li");
                li.innerText = `🔄 ${fn}()`;
                sig1AffectedList.appendChild(li);
            });
        }

        // Signal 2
        const traces = data.execution_traces.test_traces || {};
        sig2TestCount.innerText = `${Object.keys(traces).length} tests`;
        traceMatrixBody.innerHTML = "";
        for (const [test, fns] of Object.entries(traces)) {
            const tr = document.createElement("tr");
            const callsMod = fns.some(f => data.modified_functions.includes(f));
            tr.innerHTML = `
                <td><code>${test}</code></td>
                <td><span style="color: ${callsMod ? '#38bdf8' : '#94a3b8'}">${fns.join(', ') || 'none'}</span></td>
            `;
            traceMatrixBody.appendChild(tr);
        }

        // Signal 3
        sig3Source.innerText = data.llm_reasoning.source;
        sig3Summary.innerText = data.llm_reasoning.change_summary;
        if (data.llm_reasoning.is_boundary_regression) {
            boundaryAlertCard.classList.remove("hidden");
        } else {
            boundaryAlertCard.classList.add("hidden");
        }

        sig3HypothesesList.innerHTML = "";
        (data.llm_reasoning.hypotheses || []).forEach(h => {
            const li = document.createElement("li");
            li.innerText = `• ${h}`;
            sig3HypothesesList.appendChild(li);
        });

        // Tab 2 Suite Render
        renderTestQueue(data.test_selection.selected_tests, data.test_selection.total_candidates);
    }

    function renderTestQueue(selectedTests, totalCandidates) {
        metricSelectedCount.innerText = `${selectedTests.length} / ${totalCandidates}`;
        metricCandidates.innerText = `Budget: ${sliderBudget.value} tests`;

        testQueueBody.innerHTML = "";
        selectedTests.forEach(t => {
            const tr = document.createElement("tr");
            tr.id = `row-${t.test_name}`;
            tr.innerHTML = `
                <td class="text-center font-bold">#${t.rank}</td>
                <td><code>${t.test_name}</code></td>
                <td><strong style="color: #818cf8;">${t.total_score.toFixed(3)}</strong></td>
                <td>${t.score_dep.toFixed(2)}</td>
                <td>${t.score_trace.toFixed(2)}</td>
                <td>${t.score_llm.toFixed(2)}</td>
                <td><span class="badge badge-queued" id="badge-${t.test_name}">QUEUED</span></td>
                <td class="text-sm text-dim">${t.rationale}</td>
            `;
            testQueueBody.appendChild(tr);
        });
    }

    async function executeTests() {
        if (!appState.analysis?.test_selection?.selected_tests) {
            await runAnalysis();
        }

        const selectedTests = appState.analysis.test_selection.selected_tests;
        const testNames = selectedTests.map(t => t.test_name);

        btnRunTests.innerText = "Executing via Pytest...";
        btnRunTests.disabled = true;

        try {
            const res = await fetch("/api/run-tests", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ test_names: testNames })
            });
            const data = await res.json();
            appState.testRun = data;
            renderTestRunResults(data);
        } finally {
            btnRunTests.innerText = "▶ Execute Prioritized Tests";
            btnRunTests.disabled = false;
        }
    }

    function renderTestRunResults(data) {
        metricRegressionsCount.innerText = data.regressions_count;
        const rate = Math.round((data.regressions_count / 3) * 100);
        metricRegressionRate.innerText = `Caught: ${rate}% of 3 regressions`;
        metricEfficiency.innerText = `${data.detection_efficiency.toFixed(2)}`;
        metricDuration.innerText = `${data.total_duration}s`;

        failureCardsList.innerHTML = "";
        let hasFailures = false;

        data.results.forEach(item => {
            const badge = document.getElementById(`badge-${item.test_name}`);
            if (badge) {
                if (item.status === "PASSED") {
                    badge.className = "badge badge-pass";
                    badge.innerText = "PASSED";
                } else {
                    badge.className = "badge badge-fail";
                    badge.innerText = "REGRESSION";
                }
            }

            if (item.status !== "PASSED") {
                hasFailures = true;
                const card = document.createElement("div");
                card.className = "failure-card";
                card.innerHTML = `
                    <div class="failure-card-header">
                        <span>❌ Regression in <code>${item.test_name}</code></span>
                        <span>${item.duration}s</span>
                    </div>
                    <pre>${item.error_message || "Assertion failed"}</pre>
                `;
                failureCardsList.appendChild(card);
            }
        });

        if (hasFailures) {
            failureLogsSection.classList.remove("hidden");
        } else {
            failureLogsSection.classList.add("hidden");
        }
    }

    async function runBenchmark() {
        btnRunBenchmark.innerText = "Benchmarking...";
        btnRunBenchmark.disabled = true;

        try {
            const payload = {
                budget: parseInt(sliderBudget.value),
                w_dep: parseFloat(sliderWDep.value),
                w_trace: parseFloat(sliderWTrace.value),
                w_llm: parseFloat(sliderWLlm.value),
                known_regression_tests: document.getElementById("knownRegressionTests").value
                    .split(",")
                    .map(name => name.trim())
                    .filter(Boolean)
            };

            const res = await fetch("/api/evaluate", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || "The benchmark could not be completed.");
            appState.benchmark = data;
            renderBenchmark(data);
        } catch (error) {
            winTitle.innerText = "Benchmark unavailable";
            winDesc.innerText = error.message;
        } finally {
            btnRunBenchmark.innerText = "🔄 Re-Run Benchmark";
            btnRunBenchmark.disabled = false;
        }
    }

    function renderBenchmark(data) {
        benchmarkBody.innerHTML = "";
        chartBarsContainer.innerHTML = "";

        data.approaches.forEach(a => {
            const tr = document.createElement("tr");
            const highlight = a.is_proposed ? 'style="font-weight: 700; color: #a5b4fc;"' : '';
            const efficiency = a.detection_efficiency;
            tr.innerHTML = `
                <td ${highlight}>${a.name} ${a.is_proposed ? '⭐ (Proposed)' : ''}</td>
                <td class="text-center">${a.tests_executed}</td>
                <td class="text-center" style="color: #f43f5e; font-weight: bold;">${a.observed_failure_count}</td>
                <td class="text-center">${a.regressions_detected ?? "N/A"}</td>
                <td class="text-center">${a.detection_rate_pct == null ? "N/A" : `${a.detection_rate_pct}%`}</td>
                <td class="text-center"><strong style="color: #fbbf24;">${efficiency == null ? "N/A" : efficiency.toFixed(3)}</strong></td>
                <td class="text-center">${a.duration}s</td>
            `;
            benchmarkBody.appendChild(tr);

            // Bar chart row
            const barRow = document.createElement("div");
            barRow.className = "bar-row";
            const maxEff = 1.0;
            const pct = efficiency == null ? 0 : Math.min(Math.round((efficiency / maxEff) * 100), 100);
            barRow.innerHTML = `
                <div class="bar-label">${a.name}</div>
                <div class="bar-track">
                    <div class="bar-fill ${a.is_proposed ? 'bar-fill-proposed' : 'bar-fill-baseline'}" style="width: ${pct}%">
                        ${efficiency == null ? "Not verified" : `${efficiency.toFixed(2)} regr/test`}
                    </div>
                </div>
            `;
            chartBarsContainer.appendChild(barRow);
        });

        if (data.winner) {
            winTitle.innerText = `🏆 Verified winner: ${data.winner}`;
            winDesc.innerText = "Winner selected using observed regression recall and regressions detected per test.";
        } else if (data.ground_truth_available) {
            winTitle.innerText = "No clear winner";
            winDesc.innerText = "The verified results are tied or no regressions were detected.";
        } else {
            winTitle.innerText = "No verified winner yet";
            winDesc.innerText = "Observed failures are shown, but known regression test IDs are needed to measure detection rates.";
        }
    }

    // Event Listeners
    btnMutate.addEventListener("click", applyMutation);
    btnRevert.addEventListener("click", revertMutation);
    btnSaveCode.addEventListener("click", saveCustomCode);
    btnRunAnalyze.addEventListener("click", runAnalysis);
    btnRunTests.addEventListener("click", executeTests);
    btnRunBenchmark.addEventListener("click", runBenchmark);

    // Initial Load Sequence
    async function init() {
        await fetchStatus();
        await runAnalysis();
        await executeTests();
        await runBenchmark();
    }

    init();
});
