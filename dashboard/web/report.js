document.addEventListener("DOMContentLoaded", async () => {
    const reportTabs = [...document.querySelectorAll(".report-tab")];
    const runTestsButton = document.getElementById("runTestsButton");
    const compareTestsButton = document.getElementById("compareTestsButton");
    const benchmarkSelectionButton = document.getElementById("benchmarkSelectionButton");
    const collectCoverageButton = document.getElementById("collectCoverageButton");
    const executionResult = document.getElementById("executionResult");
    const comparisonResult = document.getElementById("comparisonResult");
    const selectionBenchmarkResult = document.getElementById("selectionBenchmarkResult");
    const testProposals = document.getElementById("testProposals");
    const runApprovedProposalsButton = document.getElementById("runApprovedProposalsButton");
    const compareApprovedProposalsButton = document.getElementById("compareApprovedProposalsButton");
    const proposalExecutionResult = document.getElementById("proposalExecutionResult");
    const proposalComparisonResult = document.getElementById("proposalComparisonResult");
    const refreshButton = document.getElementById("refreshAnalysisButton");
    const reportMessage = document.getElementById("reportMessage");
    const budgetControl = document.getElementById("testBudget");
    const params = new URLSearchParams(window.location.search);
    const sessionId = params.get("session_id");
    let latestReport = null;

    function activateReportTab(tabId, moveFocus = false) {
        reportTabs.forEach((button) => {
            const active = button.id === tabId;
            button.classList.toggle("active", active);
            button.setAttribute("aria-selected", String(active));
            button.tabIndex = active ? 0 : -1;
            document.getElementById(button.getAttribute("aria-controls")).hidden = !active;
        });
        if (moveFocus) document.getElementById(tabId).focus();
    }

    reportTabs.forEach((button, index) => {
        button.addEventListener("click", () => activateReportTab(button.id));
        button.addEventListener("keydown", (event) => {
            let nextIndex;
            if (event.key === "ArrowDown" || event.key === "ArrowRight") nextIndex = (index + 1) % reportTabs.length;
            else if (event.key === "ArrowUp" || event.key === "ArrowLeft") nextIndex = (index - 1 + reportTabs.length) % reportTabs.length;
            else if (event.key === "Home") nextIndex = 0;
            else if (event.key === "End") nextIndex = reportTabs.length - 1;
            else return;
            event.preventDefault();
            activateReportTab(reportTabs[nextIndex].id, true);
        });
    });

    async function postJson(url, payload) {
        const response = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        window.changeEchoHandleUnauthorized(response);
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "The request could not be completed.");
        if (response.status === 202 && data.job_id) return waitForGithubActionJob(data.job_id);
        return data;
    }

    async function waitForGithubActionJob(jobId) {
        const deadline = Date.now() + 27 * 60 * 1000;
        reportMessage.textContent = "The test job is running on the free GitHub Actions runner...";
        while (Date.now() < deadline) {
            const job = await getJson(`/api/project/actions-jobs/${encodeURIComponent(jobId)}`);
            if (job.status === "completed") {
                if (!job.result || typeof job.result !== "object") {
                    throw new Error("The GitHub Actions job completed without returning a test result.");
                }
                if (job.github_actions_url) {
                    job.result.github_actions_url = job.github_actions_url;
                    reportMessage.replaceChildren(document.createTextNode("Completed on GitHub Actions. "));
                    const link = document.createElement("a");
                    link.href = job.github_actions_url;
                    link.target = "_blank";
                    link.rel = "noopener noreferrer";
                    link.textContent = "View runner log";
                    reportMessage.appendChild(link);
                }
                return job.result;
            }
            if (job.status === "failed") {
                const runLink = job.github_actions_url ? ` View the run: ${job.github_actions_url}` : "";
                const message = `${job.message || "The GitHub Actions test job failed."}${runLink}`;
                reportMessage.textContent = message;
                throw new Error(message);
            }
            await new Promise((resolve) => window.setTimeout(resolve, 2500));
        }
        const message = "The GitHub Actions job is still running. Check the Actions workflow before retrying.";
        reportMessage.textContent = message;
        throw new Error(message);
    }

    async function getJson(url) {
        const response = await fetch(url);
        window.changeEchoHandleUnauthorized(response);
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "The report could not be loaded.");
        return data;
    }

    function addText(parent, tag, text, className) {
        const element = document.createElement(tag);
        element.textContent = text;
        if (className) element.className = className;
        parent.appendChild(element);
        return element;
    }

    function renderEmpty(container, message) {
        container.replaceChildren();
        addText(container, "p", message, "empty-state");
    }

    function renderImpactMap(data) {
        const container = document.getElementById("impactMap");
        container.replaceChildren();
        const impactMap = data.dependency_graph.impact_map || { nodes: [], edges: [] };
        if (!impactMap.nodes.length) {
            renderEmpty(container, "No function paths could be mapped from this change.");
            return;
        }

        const svgNamespace = "http://www.w3.org/2000/svg";
        const layers = new Map();
        impactMap.nodes.forEach((node) => {
            if (!layers.has(node.distance)) layers.set(node.distance, []);
            layers.get(node.distance).push(node);
        });
        const depths = [...layers.keys()].sort((a, b) => a - b);
        depths.forEach((depth) => layers.get(depth).sort((a, b) => a.name.localeCompare(b.name)));
        const positions = new Map();
        let maxLayerSize = 1;
        depths.forEach((depth) => {
            const layer = layers.get(depth);
            maxLayerSize = Math.max(maxLayerSize, layer.length);
            layer.forEach((node, index) => {
                positions.set(node.name, {
                    x: 22 + depth * 220,
                    y: 22 + index * 88,
                });
            });
        });

        const svg = document.createElementNS(svgNamespace, "svg");
        const width = 220 * (Math.max(...depths) + 1);
        const height = Math.max(150, maxLayerSize * 88 + 12);
        svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
        svg.setAttribute("width", String(width));
        svg.setAttribute("height", String(height));
        svg.setAttribute("role", "img");
        svg.setAttribute("aria-label", "Call graph from changed functions to affected callers and workflows");

        const defs = document.createElementNS(svgNamespace, "defs");
        const marker = document.createElementNS(svgNamespace, "marker");
        marker.setAttribute("id", "impact-arrow");
        marker.setAttribute("viewBox", "0 0 10 10");
        marker.setAttribute("refX", "9");
        marker.setAttribute("refY", "5");
        marker.setAttribute("markerWidth", "6");
        marker.setAttribute("markerHeight", "6");
        marker.setAttribute("orient", "auto-start-reverse");
        const arrow = document.createElementNS(svgNamespace, "path");
        arrow.setAttribute("d", "M 0 0 L 10 5 L 0 10 z");
        arrow.setAttribute("class", "impact-arrow");
        marker.appendChild(arrow);
        defs.appendChild(marker);
        svg.appendChild(defs);

        impactMap.edges.forEach((edge) => {
            const from = positions.get(edge.source);
            const to = positions.get(edge.target);
            if (!from || !to) return;
            const line = document.createElementNS(svgNamespace, "line");
            line.setAttribute("x1", String(from.x + 168));
            line.setAttribute("y1", String(from.y + 30));
            line.setAttribute("x2", String(to.x - 8));
            line.setAttribute("y2", String(to.y + 30));
            line.setAttribute("class", "impact-edge");
            line.setAttribute("marker-end", "url(#impact-arrow)");
            svg.appendChild(line);
        });

        impactMap.nodes.forEach((node) => {
            const position = positions.get(node.name);
            const group = document.createElementNS(svgNamespace, "g");
            group.setAttribute("class", `impact-node impact-node--${node.role}`);
            group.setAttribute("transform", `translate(${position.x}, ${position.y})`);

            const title = document.createElementNS(svgNamespace, "title");
            title.textContent = `${node.name}()${node.file ? ` · ${node.file}` : ""}`;
            group.appendChild(title);

            const rect = document.createElementNS(svgNamespace, "rect");
            rect.setAttribute("width", "168");
            rect.setAttribute("height", "60");
            rect.setAttribute("rx", "5");
            group.appendChild(rect);

            const name = document.createElementNS(svgNamespace, "text");
            name.setAttribute("x", "84");
            name.setAttribute("y", "25");
            name.setAttribute("class", "impact-node-name");
            name.textContent = node.name.length > 23 ? `${node.name.slice(0, 20)}...` : node.name;
            group.appendChild(name);

            const role = document.createElementNS(svgNamespace, "text");
            role.setAttribute("x", "84");
            role.setAttribute("y", "44");
            role.setAttribute("class", "impact-node-file");
            role.textContent = node.role === "modified"
                ? "CHANGED FUNCTION"
                : node.role === "workflow" ? "POTENTIAL WORKFLOW" : (node.file || "AFFECTED CALLER");
            group.appendChild(role);
            svg.appendChild(group);
        });

        container.appendChild(svg);
        if (impactMap.truncated) {
            addText(container, "p", `Showing the 60 closest functions of ${impactMap.affected_function_count} affected functions.`, "small-note");
        }
    }

    function renderRisks(risks) {
        const riskList = document.getElementById("riskList");
        riskList.replaceChildren();
        if (!risks.length) {
            renderEmpty(riskList, "No modified function had enough information for a risk explanation.");
            return;
        }
        risks.forEach((risk) => {
            const card = document.createElement("article");
            card.className = "risk-card";
            addText(card, "h4", `${risk.function}()`, "risk-title");
            if (risk.file) addText(card, "p", risk.file, "risk-file");

            [
                ["What changed", risk.what_changed],
                ["What might break", risk.what_might_break],
                ["Why it could break", risk.why_it_could_break],
                ["Potential workflows to test", risk.affected_workflows.length
                    ? risk.affected_workflows.map((name) => `${name}()`).join(", ")
                    : "No downstream workflow was found in the call graph."],
            ].forEach(([label, value]) => {
                const row = document.createElement("div");
                row.className = "risk-detail";
                addText(row, "strong", label);
                addText(row, "p", value);
                card.appendChild(row);
            });

            const tests = document.createElement("div");
            tests.className = "risk-detail";
            addText(tests, "strong", "Tests to run");
            const testList = document.createElement("ul");
            testList.className = "risk-test-list";
            risk.tests_to_run.forEach((test) => {
                const item = document.createElement("li");
                addText(item, "code", test.name);
                addText(item, "p", test.reason);
                testList.appendChild(item);
            });
            if (!risk.tests_to_run.length) {
                addText(testList, "li", "No existing test or suggested scenario was available.");
            }
            tests.appendChild(testList);
            card.appendChild(tests);
            riskList.appendChild(card);
        });
    }

    function renderReview(data) {
        const reasoning = data.llm_reasoning || {};
        const facts = document.getElementById("reviewFacts");
        facts.replaceChildren();
        document.getElementById("reviewSource").textContent =
            (reasoning.source || "Unknown source").replaceAll("_", " ");

        const boundary = reasoning.is_boundary_regression;
        const factValues = [
            {
                label: "Change type",
                value: boundary === true ? "Boundary behavior flagged" : "Behavioral change detected",
                style: boundary === true ? "review-fact--attention" : "",
            },
            {
                label: "Functions changed",
                value: data.modified_functions.map((item) => `${item.name}()`).join(", ") || "No function mapped",
                style: "",
            },
            {
                label: "Potential workflows",
                value: data.affected_workflows.length
                    ? data.affected_workflows.map((name) => `${name}()`).join(", ")
                    : "No downstream callers found",
                style: "",
            },
        ];
        factValues.forEach((fact) => {
            const card = document.createElement("div");
            card.className = `review-fact ${fact.style}`.trim();
            addText(card, "span", fact.label, "content-label");
            addText(card, "strong", fact.value);
            facts.appendChild(card);
        });

        document.getElementById("semanticSummary").textContent =
            reasoning.behavioral_impact || reasoning.summary || "No behavioral explanation was provided.";

        const scenarios = document.getElementById("scenarioList");
        scenarios.replaceChildren();
        const suggested = reasoning.suggested_test_cases || [];
        if (suggested.length) {
            suggested.forEach((scenario, index) => {
                const item = document.createElement("li");
                addText(item, "span", `0${index + 1}`, "scenario-number");
                addText(item, "p", scenario);
                scenarios.appendChild(item);
            });
        } else {
            const item = document.createElement("li");
            addText(item, "span", "01", "scenario-number");
            addText(item, "p", "Review the changed behavior and add a direct regression test for the modified function.");
            scenarios.appendChild(item);
        }

        const hypotheses = document.getElementById("reviewHypotheses");
        hypotheses.replaceChildren();
        if (reasoning.hypotheses && reasoning.hypotheses.length) {
            addText(hypotheses, "span", "Analysis assumptions to verify", "content-label");
            const list = document.createElement("ul");
            reasoning.hypotheses.forEach((hypothesis) => addText(list, "li", hypothesis));
            hypotheses.appendChild(list);
        }
    }

    function renderFileChips(container, files, emptyMessage) {
        container.replaceChildren();
        if (!files.length) {
            addText(container, "p", emptyMessage, "file-chip-empty");
            return;
        }
        files.forEach((file) => addText(container, "code", file, "file-chip"));
    }

    function renderSyncGuide(data) {
        const comparison = data.project_comparison || {};
        document.getElementById("comparisonSummary").textContent =
            comparison.natural_language || "Review the changed files alongside their callers before carrying this change into another branch or release.";

        const projects = document.getElementById("comparisonProjects");
        projects.replaceChildren();
        [
            ["Baseline", comparison.baseline_name || "Earlier version", "project-version--baseline"],
            ["Updated project", comparison.modified_name || data.project_name || "Current version", "project-version--updated"],
        ].forEach(([label, name, style]) => {
            const card = document.createElement("div");
            card.className = `project-version ${style}`;
            addText(card, "span", label, "content-label");
            addText(card, "strong", name);
            projects.appendChild(card);
        });

        renderFileChips(
            document.getElementById("changedFileList"),
            comparison.changed_files || data.changed_files || [],
            "No changed file paths identified.",
        );
        renderFileChips(
            document.getElementById("affectedFileList"),
            comparison.affected_files || [],
            "No separate impacted files found in the call graph.",
        );

        const actions = document.getElementById("comparisonList");
        actions.replaceChildren();
        (comparison.sync_actions || []).forEach((action, index) => {
            const item = document.createElement("li");
            addText(item, "span", `0${index + 1}`, "sync-action-number");
            addText(item, "p", action);
            actions.appendChild(item);
        });
        if (!actions.children.length) {
            addText(actions, "li", "Review the changed code, validate downstream callers, and add a regression test before syncing.");
        }
    }

    function getWarningGuidance(warning) {
        const lower = warning.toLowerCase();
        if (lower.includes("offline heuristic")) {
            return ["AI reasoning is heuristic-based", "Treat semantic predictions as suggestions; review the diff and test outcomes directly."];
        }
        if (lower.includes("execution is disabled") || lower.includes("sandbox_image")) {
            return ["Tests cannot run yet", "Configure CHANGEECHO_SANDBOX_IMAGE with a trusted test image and make sure Docker is available."];
        }
        if (lower.includes("no execution traces")) {
            return ["No runtime evidence yet", "Run the selected tests in the sandbox, then refresh the ranking with collected traces."];
        }
        if (lower.includes("no existing python tests")) {
            return ["No executable tests found", "Add a regression test for the changed behavior; suggested scenarios are drafts only."];
        }
        if (lower.includes("outside the current python ast analysis")) {
            return ["Part of this change is not analyzed", "Review the listed non-Python files manually; the call graph only covers supported Python code."];
        }
        if (lower.includes("could not parse")) {
            return ["Some source could not be parsed", "Fix or inspect the reported syntax issue; affected-function analysis may be incomplete."];
        }
        if (lower.includes("no changed python function") || lower.includes("no changed files were parsed")) {
            return ["Change could not be mapped completely", "Check the diff format and file paths, then provide a unified Git diff that includes the changed function."];
        }
        return ["Review this analysis note", "Use the analyzed diff and available test evidence to decide whether additional manual checks are needed."];
    }

    function renderLimitations(data) {
        const coverage = document.getElementById("coverageGrid");
        coverage.replaceChildren();
        const warningItems = data.warnings || [];
        const coverageItems = [
            {
                label: "Static analysis",
                value: `${data.dependency_graph.function_count} functions mapped`,
                note: data.modified_functions.length
                    ? "Python functions and caller paths were inspected."
                    : "No changed function was mapped to the Python call graph.",
                status: data.modified_functions.length ? "Available" : "Limited",
            },
            {
                label: "Runtime traces",
                value: `${data.trace_count} test${data.trace_count === 1 ? "" : "s"} traced`,
                note: data.trace_count
                    ? "Observed calls can help refine test ranking."
                    : "The analysis has no observed test execution paths yet.",
                status: data.trace_count ? "Observed" : "Not collected",
            },
            {
                label: "Isolated execution",
                value: data.sandbox_configured ? "Sandbox configured" : "Sandbox unavailable",
                note: data.sandbox_configured
                    ? data.execution_backend === "github-actions"
                        ? "Public GitHub projects run in a network-disabled Docker sandbox on the free GitHub Actions runner."
                        : "Tests run in a network-disabled Docker sandbox using the configured image."
                    : "Predictions have not been verified by running tests.",
                status: data.sandbox_configured ? "Ready to try" : "Needs setup",
            },
            {
                label: "AI reasoning",
                value: (data.llm_reasoning.source || "Unknown").replaceAll("_", " "),
                note: data.llm_reasoning.source === "GEMINI_API"
                    ? "Generated reasoning is advisory and should be checked against test evidence."
                    : "Offline heuristic is less comprehensive than an LLM-backed review.",
                status: "Advisory",
            },
        ];
        coverageItems.forEach((item) => {
            const card = document.createElement("article");
            card.className = "coverage-card";
            addText(card, "span", item.label, "content-label");
            addText(card, "strong", item.value);
            addText(card, "p", item.note);
            addText(card, "span", item.status, "coverage-status");
            coverage.appendChild(card);
        });

        document.getElementById("limitationCount").textContent =
            `${warningItems.length} note${warningItems.length === 1 ? "" : "s"}`;
        const warningList = document.getElementById("warningList");
        warningList.replaceChildren();
        if (!warningItems.length) {
            const item = document.createElement("li");
            item.className = "warning-card warning-card--clear";
            addText(item, "strong", "No known analysis gaps");
            addText(item, "p", "Review the suggested tests and verify the behavior that matters to your users.");
            warningList.appendChild(item);
            return;
        }
        warningItems.forEach((warning) => {
            const [title, action] = getWarningGuidance(warning);
            const item = document.createElement("li");
            item.className = "warning-card";
            addText(item, "span", "ATTENTION", "warning-tag");
            addText(item, "strong", title);
            addText(item, "p", warning);
            addText(item, "p", action, "warning-action");
            warningList.appendChild(item);
        });
    }

    function renderDiff(data) {
        const diffOutput = document.getElementById("diffOutput");
        diffOutput.replaceChildren();
        const diffText = data.diff_text || "";
        const lines = diffText.split(/\r?\n/);
        const files = [];
        let current = null;
        lines.forEach((line) => {
            if (line.startsWith("diff --git ")) {
                current = { path: line.split(" b/").pop() || line, lines: [], additions: 0, deletions: 0 };
                files.push(current);
            } else if (current) {
                current.lines.push(line);
                if (line.startsWith("+") && !line.startsWith("+++")) current.additions += 1;
                if (line.startsWith("-") && !line.startsWith("---")) current.deletions += 1;
            } else if (line) {
                current = { path: "Analyzed changes", lines: [line], additions: 0, deletions: 0 };
                files.push(current);
            }
        });
        if (!files.length && data.changed_files.length) {
            data.changed_files.forEach((path) => {
                files.push({ path, lines: [], additions: 0, deletions: 0 });
            });
        }
        const added = files.reduce((count, file) => count + file.additions, 0);
        const removed = files.reduce((count, file) => count + file.deletions, 0);
        document.getElementById("diffFileMeta").textContent =
            `${files.length} file${files.length === 1 ? "" : "s"}`;
        const summary = document.getElementById("diffSummary");
        summary.replaceChildren();
        [
            [`${files.length}`, "files"],
            [`+${added}`, "added lines"],
            [`−${removed}`, "removed lines"],
        ].forEach(([value, label]) => {
            const stat = document.createElement("div");
            stat.className = "diff-stat";
            addText(stat, "strong", value);
            addText(stat, "span", label);
            summary.appendChild(stat);
        });

        files.forEach((file) => {
            const section = document.createElement("section");
            section.className = "diff-file-section";
            const header = document.createElement("div");
            header.className = "diff-file-heading";
            addText(header, "code", file.path);
            addText(header, "span", `+${file.additions}  −${file.deletions}`, "diff-file-count");
            section.appendChild(header);
            const body = document.createElement("pre");
            body.className = "diff-file-lines";
            if (!file.lines.length) {
                addText(body, "span", "No patch lines were included for this file.", "diff-line diff-line--empty");
            }
            file.lines.forEach((line) => {
                const row = document.createElement("span");
                let lineClass = "diff-line";
                if (line.startsWith("+") && !line.startsWith("+++")) lineClass += " diff-line--added";
                else if (line.startsWith("-") && !line.startsWith("---")) lineClass += " diff-line--removed";
                else if (line.startsWith("@@")) lineClass += " diff-line--hunk";
                row.className = lineClass;
                row.textContent = line || " ";
                body.appendChild(row);
            });
            section.appendChild(body);
            diffOutput.appendChild(section);
        });
        if (!files.length) {
            renderEmpty(diffOutput, "No analyzed diff was available for this report.");
        }
    }

    function renderTestProposals(data) {
        const proposals = data.proposed_tests || [];
        testProposals.replaceChildren();
        document.getElementById("proposalMeta").textContent =
            `${proposals.length} proposal${proposals.length === 1 ? "" : "s"}`;

        if (!proposals.length) {
            renderEmpty(
                testProposals,
                "Executable drafts are generated only when ChangeEcho can infer concrete inputs and expected behavior from supported comparison, guard-condition, or literal return changes.",
            );
        } else {
            proposals.forEach((proposal) => {
                const card = document.createElement("article");
                card.className = "proposal-card";
                addText(card, "h4", proposal.test_name, "proposal-title");
                addText(card, "span", proposal.status || "PROPOSED", `proposal-status proposal-status--${(proposal.status || "PROPOSED").toLowerCase()}`);
                addText(card, "p", `${proposal.category} · ${proposal.target_function}`, "proposal-target");

                [
                    ["Inputs", JSON.stringify(proposal.inputs || {}, null, 2)],
                    ["Expected behavior", proposal.expected_behavior || "Not specified."],
                    ["Reasoning", proposal.reasoning || "Not specified."],
                ].forEach(([label, value]) => {
                    const detail = document.createElement("div");
                    detail.className = "proposal-detail";
                    addText(detail, "strong", label);
                    if (label === "Inputs") addText(detail, "pre", value);
                    else addText(detail, "p", value);
                    card.appendChild(detail);
                });

                const codeDetails = document.createElement("details");
                codeDetails.className = "proposal-code";
                addText(codeDetails, "summary", "Review proposed pytest code");
                addText(codeDetails, "pre", proposal.code || "No executable test code is available.");
                card.appendChild(codeDetails);

                if (proposal.execution_result) {
                    const outcome = document.createElement("div");
                    outcome.className = "proposal-outcome";
                    addText(
                        outcome,
                        "strong",
                        proposal.execution_result.observed
                            ? `Observed test result: ${proposal.execution_result.status}`
                            : "Test outcome not observed",
                    );
                    if (proposal.execution_result.message) {
                        addText(outcome, "p", proposal.execution_result.message);
                    }
                    card.appendChild(outcome);
                }

                const actions = document.createElement("div");
                actions.className = "proposal-actions";
                if ((proposal.status || "PROPOSED") === "PROPOSED") {
                    [["APPROVED", "Approve"], ["REJECTED", "Reject"]].forEach(([decision, label]) => {
                        const button = document.createElement("button");
                        button.type = "button";
                        button.className = decision === "APPROVED" ? "secondary-button" : "quiet-button";
                        button.textContent = label;
                        button.addEventListener("click", async () => {
                            button.disabled = true;
                            try {
                                const result = await postJson("/api/project/test-proposals/decision", {
                                    session_id: latestReport.session_id,
                                    proposal_id: proposal.test_id,
                                    decision,
                                });
                                const index = latestReport.proposed_tests.findIndex((item) => item.test_id === proposal.test_id);
                                latestReport.proposed_tests[index] = result.proposal;
                                renderTestProposals(latestReport);
                            } catch (error) {
                                reportMessage.textContent = error.message;
                                button.disabled = false;
                            }
                        });
                        actions.appendChild(button);
                    });
                }
                card.appendChild(actions);
                testProposals.appendChild(card);
            });
        }

        const approvedCount = proposals.filter((proposal) => proposal.status === "APPROVED").length;
        const comparableCount = proposals.filter((proposal) => ["APPROVED", "EXECUTED"].includes(proposal.status)).length;
        runApprovedProposalsButton.disabled = !data.sandbox_configured || approvedCount === 0;
        compareApprovedProposalsButton.disabled =
            !data.sandbox_configured || !data.baseline_available || comparableCount === 0;
        document.getElementById("proposalNote").textContent = !data.sandbox_configured
            ? "Execution is off until a trusted Docker image is configured."
            : comparableCount
                ? data.baseline_available
                    ? `${comparableCount} approved proposal${comparableCount === 1 ? "" : "s"} available to compare against the baseline.`
                    : approvedCount
                        ? `${approvedCount} approved proposal${approvedCount === 1 ? "" : "s"} ready to run in the sandbox.`
                        : "The approved proposals have already run; no baseline project is available to compare them."
                : "Approve a draft before running it.";
    }

    function renderProposalComparison(result) {
        proposalComparisonResult.replaceChildren();
        if (!result) {
            proposalComparisonResult.classList.add("hidden");
            return;
        }
        proposalComparisonResult.classList.remove("hidden");
        addText(proposalComparisonResult, "h4", `Generated proposal comparison ${result.status.replaceAll("_", " ")}`);
        addText(proposalComparisonResult, "p", result.message || "Comparison finished.");
        if (result.confirmed_regressions !== undefined) {
            addText(
                proposalComparisonResult,
                "p",
                `${result.confirmed_regressions} confirmed regression${result.confirmed_regressions === 1 ? "" : "s"} · ${(result.comparisons || []).length} approved proposal${(result.comparisons || []).length === 1 ? "" : "s"} compared · ${result.duration_seconds || 0}s`,
                "execution-summary",
            );
        }
        if (result.baseline_counts && result.modified_counts) {
            addText(
                proposalComparisonResult,
                "p",
                `Baseline: ${result.baseline_counts.passed || 0} passed, ${result.baseline_counts.failed || 0} failed · Modified: ${result.modified_counts.passed || 0} passed, ${result.modified_counts.failed || 0} failed`,
            );
        }
        const rows = document.createElement("div");
        rows.className = "execution-test-list";
        (result.comparisons || []).forEach((item) => {
            const row = document.createElement("div");
            row.className = `execution-test execution-test--${item.classification.toLowerCase().replaceAll("_", "-")}`;
            addText(row, "code", item.test_name);
            addText(row, "span", `${item.baseline_status} → ${item.modified_status} · ${item.classification.replaceAll("_", " ")}`);
            rows.appendChild(row);
        });
        if (rows.children.length) proposalComparisonResult.appendChild(rows);
    }

    function renderReleaseRisk(data) {
        const release = data.release_risk || {};
        const verification = data.test_verification || {};
        document.getElementById("releaseRiskStatus").textContent =
            (release.status || "UNVERIFIED").replaceAll("_", " ");
        document.getElementById("releaseRiskSummary").textContent =
            release.summary || "No release-risk assessment is available.";

        const recommendation = document.getElementById("releaseRiskRecommendation");
        recommendation.replaceChildren();
        addText(recommendation, "span", "Recommended action", "content-label");
        addText(
            recommendation,
            "p",
            release.recommendation || "Run tests and compare against the baseline before making a release decision.",
        );

        const findings = document.getElementById("verificationFindings");
        findings.replaceChildren();
        const observed = verification.findings || [];
        if (observed.length) {
            observed.forEach((finding) => {
                const row = document.createElement("div");
                row.className = `execution-test execution-test--${finding.classification.toLowerCase().replaceAll("_", "-")}`;
                addText(row, "code", finding.test_name);
                addText(
                    row,
                    "span",
                    `${finding.baseline_status} → ${finding.modified_status} · ${finding.classification.replaceAll("_", " ")}`,
                );
                findings.appendChild(row);
            });
        } else {
            addText(findings, "p", "No sandbox outcomes have been observed yet; predicted risks remain unverified.");
        }

        const details = document.getElementById("releaseRiskDetails");
        details.replaceChildren();
        const groups = [
            ["Coverage gaps", release.coverage_gaps || [], (item) => `${item.test_name}: ${item.reason}`],
            ["Affected workflows to review", (release.untested_workflows || []).map((name) => ({ name })), (item) => item.name],
            ["Predicted risks (not confirmed failures)", release.predicted_risks || [], (item) => `${item.function}: ${item.summary}`],
        ];
        groups.forEach(([label, items, describe]) => {
            const card = document.createElement("article");
            card.className = "proposal-card";
            addText(card, "strong", `${label} · ${items.length}`);
            if (items.length) {
                const list = document.createElement("ul");
                items.forEach((item) => addText(list, "li", describe(item)));
                card.appendChild(list);
            } else {
                addText(card, "p", "None identified from the current evidence.");
            }
            details.appendChild(card);
        });
    }

    function renderBaselineComparison(result) {
        comparisonResult.replaceChildren();
        if (!result) {
            comparisonResult.classList.add("hidden");
            return;
        }
        comparisonResult.classList.remove("hidden");
        addText(comparisonResult, "h4", `Baseline comparison ${result.status.replaceAll("_", " ")}`);
        addText(comparisonResult, "p", result.message || "Comparison finished.");
        if (result.confirmed_regressions !== undefined) {
            addText(
                comparisonResult,
                "p",
                `${result.confirmed_regressions} confirmed regression${result.confirmed_regressions === 1 ? "" : "s"} · ${(result.comparisons || []).length} test${(result.comparisons || []).length === 1 ? "" : "s"} compared · ${result.duration_seconds || 0}s`,
                "execution-summary",
            );
        }
        if (result.baseline_counts && result.modified_counts) {
            addText(
                comparisonResult,
                "p",
                `Baseline: ${result.baseline_counts.passed || 0} passed, ${result.baseline_counts.failed || 0} failed · Modified: ${result.modified_counts.passed || 0} passed, ${result.modified_counts.failed || 0} failed`,
            );
        }
        const rows = document.createElement("div");
        rows.className = "execution-test-list";
        (result.comparisons || []).forEach((item) => {
            const row = document.createElement("div");
            const category = item.classification.toLowerCase().replaceAll("_", "-");
            row.className = `execution-test execution-test--${category}`;
            addText(row, "code", item.test_name);
            addText(row, "span", `${item.baseline_status} → ${item.modified_status} · ${item.classification.replaceAll("_", " ")}`);
            rows.appendChild(row);
        });
        if (rows.children.length) comparisonResult.appendChild(rows);
    }

    function renderSelectionBenchmark(result) {
        selectionBenchmarkResult.replaceChildren();
        if (!result) {
            selectionBenchmarkResult.classList.add("hidden");
            return;
        }
        selectionBenchmarkResult.classList.remove("hidden");
        addText(selectionBenchmarkResult, "h4", `Selector benchmark ${result.status.replaceAll("_", " ")}`);
        addText(selectionBenchmarkResult, "p", result.message || "Benchmark finished.");
        if (result.known_regression_count !== undefined) {
            addText(
                selectionBenchmarkResult,
                "p",
                `${result.known_regression_count} confirmed regressions · ${result.comparable_test_count} tests compared across both versions · ${(result.modified_only_failures || []).length} modified-only failures · ${result.duration_seconds || 0}s`,
                "execution-summary",
            );
        }
        (result.modified_only_failures || []).forEach((testName) => {
            const row = document.createElement("div");
            row.className = "execution-test execution-test--failed";
            addText(row, "code", testName);
            addText(row, "span", "Failed on modified project; absent from baseline");
            selectionBenchmarkResult.appendChild(row);
        });
        (result.approaches || []).forEach((approach) => {
            const row = document.createElement("div");
            row.className = "execution-test";
            addText(row, "strong", approach.name);
            const recall = approach.detection_rate_pct == null
                ? "N/A"
                : `${approach.detection_rate_pct}%`;
            addText(
                row,
                "span",
                `${approach.regressions_detected} regression${approach.regressions_detected === 1 ? "" : "s"} caught · ${recall} recall · ${approach.tests_selected} tests selected`,
            );
            selectionBenchmarkResult.appendChild(row);
        });
        if (result.winner) {
            addText(selectionBenchmarkResult, "p", `Verified winner: ${result.winner}`, "execution-summary");
        }
        if (result.excluded_tests && result.excluded_tests.length) {
            addText(
                selectionBenchmarkResult,
                "p",
                `${result.excluded_tests.length} tests were excluded because they are not present in both project versions.`,
                "small-note",
            );
        }
        if (result.missing_in_baseline && result.missing_in_baseline.length) {
            addText(comparisonResult, "p", `Not present in baseline: ${result.missing_in_baseline.join(", ")}`);
        }
        if (result.baseline && result.baseline.output) {
            addText(comparisonResult, "h4", "Baseline runner output");
            addText(comparisonResult, "pre", result.baseline.output);
        }
        if (result.modified && result.modified.output) {
            addText(comparisonResult, "h4", "Modified runner output");
            addText(comparisonResult, "pre", result.modified.output);
        }
    }

    function renderReport(data) {
        latestReport = data;
        data.proposed_tests = data.proposed_tests || [];
        document.getElementById("reportProject").textContent = data.project_name || "Project analysis";
        document.getElementById("reportSource").textContent = `${data.source} · ${data.llm_reasoning.source.replaceAll("_", " ")}`;
        const badge = document.getElementById("analysisBadge");
        badge.textContent = data.analysis_status === "ready" ? "ANALYSIS READY" : "PARTIAL EVIDENCE";
        badge.classList.toggle("ready", data.analysis_status === "ready");
        document.getElementById("changedCount").textContent = data.changed_files.length;
        document.getElementById("workflowCount").textContent = data.affected_workflows.length;
        document.getElementById("testCount").textContent = data.tests_found;
        document.getElementById("traceCount").textContent = data.trace_count;
        document.getElementById("functionCount").textContent = `${data.dependency_graph.function_count} functions mapped`;
        document.getElementById("selectionMeta").textContent = `${data.selected_tests.length} selected · budget ${budgetControl.value}`;
        renderDiff(data);

        const workflowList = document.getElementById("workflowList");
        renderImpactMap(data);
        renderRisks(data.risks || []);
        workflowList.replaceChildren();
        if (data.affected_workflows.length) {
            data.affected_workflows.forEach((name) => {
                const row = document.createElement("div");
                row.className = "name-item";
                addText(row, "code", `${name}()`);
                workflowList.appendChild(row);
            });
        } else {
            renderEmpty(workflowList, "No downstream callers were identified in the Python call graph.");
        }

        const testList = document.getElementById("testList");
        testList.replaceChildren();
        if (data.selected_tests.length) {
            data.selected_tests.forEach((test) => {
                const row = document.createElement("div");
                row.className = "test-row";
                addText(row, "span", `Priority ${test.rank}`, "test-rank");
                addText(row, "code", test.test_name, "test-name");
                addText(row, "span", test.total_score.toFixed(3), "test-score");
                addText(row, "span", test.rationale, "test-rationale");
                testList.appendChild(row);
            });
        } else {
            renderEmpty(testList, "No existing tests were available to rank.");
        }

        renderReview(data);
        renderSyncGuide(data);
        renderLimitations(data);
        renderTestProposals(data);
        renderBaselineComparison(data.test_comparison);
        renderSelectionBenchmark(data.selection_benchmark);
        renderProposalComparison(data.proposal_comparison);
        renderReleaseRisk(data);

        const canRun = data.sandbox_configured && data.selected_tests.length > 0;
        runTestsButton.disabled = !canRun;
        compareTestsButton.disabled = !(canRun && data.baseline_available);
        benchmarkSelectionButton.disabled = !(data.sandbox_configured && data.baseline_available && data.tests_found > 0);
        collectCoverageButton.disabled = !(data.sandbox_configured && data.tests_found > 0);
        document.getElementById("sandboxNote").textContent = data.sandbox_configured
            ? data.execution_backend === "github-actions"
                ? "Tests run asynchronously in a network-disabled Docker sandbox on GitHub Actions for public GitHub repositories."
                : (data.baseline_available
                ? "Run selected tests or compare matching tests against the baseline in isolated containers."
                : (data.selected_tests.length ? "Runs tests in priority order with network disabled and resource limits." : "No existing tests to execute."))
            : "Execution is off until a trusted Docker image is configured.";
        activateReportTab("testsTab");
    }

    if (!sessionId) {
        reportMessage.textContent = "No analysis session was provided. Start a new analysis to continue.";
    } else {
        const requestedBudget = params.get("budget");
        if (["3", "5", "10", "20"].includes(requestedBudget)) budgetControl.value = requestedBudget;
        try {
            renderReport(await getJson(`/api/project/report/${encodeURIComponent(sessionId)}`));
        } catch (error) {
            reportMessage.textContent = error.message;
        }
    }

    runTestsButton.addEventListener("click", async () => {
        if (!latestReport) return;
        runTestsButton.disabled = true;
        runTestsButton.textContent = "Running selected tests...";
        executionResult.classList.remove("hidden");
        executionResult.replaceChildren();
        addText(executionResult, "p", latestReport.execution_backend === "github-actions"
            ? "Tests are running on GitHub Actions in a network-disabled Docker container."
            : "Tests are running in a network-disabled Docker container.");
        try {
            const result = await postJson("/api/project/run-tests", {
                session_id: latestReport.session_id,
                test_names: latestReport.selected_tests.map((test) => test.test_name),
            });
            executionResult.replaceChildren();
            addText(executionResult, "h4", `Execution ${result.status.replaceAll("_", " ")}`);
            addText(executionResult, "p", result.message || "The isolated test run finished.");
            if (result.counts) {
                const { passed = 0, failed = 0, skipped = 0, not_reported = 0 } = result.counts;
                addText(
                    executionResult,
                    "p",
                    `${passed} passed · ${failed} failed · ${skipped} skipped · ${not_reported} without a result · ${result.duration_seconds || 0}s`,
                    "execution-summary",
                );
            }
            if (result.test_count) {
                const perTestResults = document.createElement("div");
                perTestResults.className = "execution-test-list";
                latestReport.selected_tests.forEach((test) => {
                    const status = (result.results || {})[test.test_name] || "NO RESULT";
                    const row = document.createElement("div");
                    row.className = `execution-test execution-test--${status.toLowerCase().replaceAll(" ", "-")}`;
                    addText(row, "code", test.test_name);
                    addText(row, "span", status);
                    perTestResults.appendChild(row);
                });
                executionResult.appendChild(perTestResults);
            }
            if (result.output) addText(executionResult, "pre", result.output);
            if (result.traces && Object.keys(result.traces).length) {
                latestReport.trace_count = Object.keys(result.traces).length;
                latestReport.traces = result.traces;
                document.getElementById("traceCount").textContent = latestReport.trace_count;
                refreshButton.classList.remove("hidden");
            }
        } catch (error) {
            executionResult.replaceChildren();
            addText(executionResult, "h4", "Execution unavailable");
            addText(executionResult, "p", error.message);
        } finally {
            runTestsButton.disabled = !(latestReport && latestReport.sandbox_configured && latestReport.selected_tests.length);
            runTestsButton.textContent = "Run selected tests";
        }
    });

    collectCoverageButton.addEventListener("click", async () => {
        if (!latestReport) return;
        collectCoverageButton.disabled = true;
        collectCoverageButton.textContent = "Collecting coverage...";
        executionResult.classList.remove("hidden");
        executionResult.replaceChildren();
        addText(executionResult, "p", latestReport.execution_backend === "github-actions"
            ? "Running the suite on GitHub Actions in a network-disabled Docker container to record which lines each test executes."
            : "Running the suite once in a network-disabled Docker container to record which lines each test executes.");
        try {
            const result = await postJson("/api/project/collect-coverage", { session_id: latestReport.session_id });
            executionResult.replaceChildren();
            addText(executionResult, "h4", `Coverage ${result.status.replaceAll("_", " ")}`);
            addText(executionResult, "p", result.message || "The coverage run finished.");
            if (result.coverage) {
                addText(
                    executionResult,
                    "p",
                    `${result.coverage.tests_with_line_coverage} of ${result.coverage.tests_run} tests have line coverage` + (result.coverage.truncated ? " (suite larger than the per-run limit; only the first tests were covered)" : ""),
                    "execution-summary",
                );
                refreshButton.classList.remove("hidden");
            }
        } catch (error) {
            executionResult.replaceChildren();
            addText(executionResult, "h4", "Coverage collection unavailable");
            addText(executionResult, "p", error.message);
        } finally {
            collectCoverageButton.disabled = !(latestReport && latestReport.sandbox_configured && latestReport.tests_found > 0);
            collectCoverageButton.textContent = "Collect coverage";
        }
    });

    compareTestsButton.addEventListener("click", async () => {
        if (!latestReport || !latestReport.baseline_available) return;
        compareTestsButton.disabled = true;
        compareTestsButton.textContent = "Comparing project versions...";
        comparisonResult.classList.remove("hidden");
        comparisonResult.replaceChildren();
        addText(comparisonResult, "p", latestReport.execution_backend === "github-actions"
            ? "Running the same selected tests on GitHub Actions against baseline and modified projects in separate network-disabled Docker containers."
            : "Running the same selected tests against baseline and modified projects in separate network-disabled Docker containers.");
        try {
            const result = await postJson("/api/project/compare-tests", {
                session_id: latestReport.session_id,
                test_names: latestReport.selected_tests.map((test) => test.test_name),
            });
            latestReport.test_comparison = result;
            renderBaselineComparison(result);
            if (result.modified && result.modified.traces && Object.keys(result.modified.traces).length) {
                latestReport.trace_count = Object.keys(result.modified.traces).length;
                latestReport.traces = result.modified.traces;
                document.getElementById("traceCount").textContent = latestReport.trace_count;
                refreshButton.classList.remove("hidden");
            }
        } catch (error) {
            comparisonResult.replaceChildren();
            addText(comparisonResult, "h4", "Comparison unavailable");
            addText(comparisonResult, "p", error.message);
        } finally {
            compareTestsButton.disabled = !(latestReport && latestReport.sandbox_configured && latestReport.baseline_available && latestReport.selected_tests.length);
            compareTestsButton.textContent = "Compare baseline vs modified";
        }
    });

    benchmarkSelectionButton.addEventListener("click", async () => {
        if (!latestReport || !latestReport.baseline_available) return;
        benchmarkSelectionButton.disabled = true;
        benchmarkSelectionButton.textContent = "Running full-suite comparison...";
        selectionBenchmarkResult.classList.remove("hidden");
        selectionBenchmarkResult.replaceChildren();
        addText(
            selectionBenchmarkResult,
            "p",
            "Running all comparable tests on both project versions in the network-disabled sandbox to establish confirmed regression ground truth.",
        );
        try {
            const result = await postJson("/api/project/evaluate-selection", {
                session_id: latestReport.session_id,
                budget: Number(budgetControl.value),
            });
            latestReport.selection_benchmark = result;
            renderSelectionBenchmark(result);
        } catch (error) {
            selectionBenchmarkResult.replaceChildren();
            addText(selectionBenchmarkResult, "h4", "Selector benchmark unavailable");
            addText(selectionBenchmarkResult, "p", error.message);
        } finally {
            benchmarkSelectionButton.disabled = !(
                latestReport
                && latestReport.sandbox_configured
                && latestReport.baseline_available
                && latestReport.tests_found > 0
            );
            benchmarkSelectionButton.textContent = "Benchmark selectors";
        }
    });

    runApprovedProposalsButton.addEventListener("click", async () => {
        if (!latestReport) return;
        const approved = latestReport.proposed_tests.filter((proposal) => proposal.status === "APPROVED");
        if (!approved.length) return;
        runApprovedProposalsButton.disabled = true;
        runApprovedProposalsButton.textContent = "Running approved proposals...";
        proposalExecutionResult.classList.remove("hidden");
        proposalExecutionResult.replaceChildren();
        addText(proposalExecutionResult, "p", "Approved generated tests are running in a network-disabled Docker container.");
        try {
            const result = await postJson("/api/project/run-test-proposals", {
                session_id: latestReport.session_id,
                proposal_ids: approved.map((proposal) => proposal.test_id),
            });
            proposalExecutionResult.replaceChildren();
            addText(proposalExecutionResult, "h4", `Execution ${result.status.replaceAll("_", " ")}`);
            addText(proposalExecutionResult, "p", result.message || "The isolated test run finished.");
            if (result.counts) {
                const { passed = 0, failed = 0, skipped = 0, not_reported = 0 } = result.counts;
                addText(
                    proposalExecutionResult,
                    "p",
                    `${passed} passed · ${failed} failed · ${skipped} skipped · ${not_reported} without an observed result · ${result.duration_seconds || 0}s`,
                    "execution-summary",
                );
            }
            if (result.output) addText(proposalExecutionResult, "pre", result.output);
            latestReport = await getJson(`/api/project/report/${encodeURIComponent(latestReport.session_id)}`);
            renderTestProposals(latestReport);
        } catch (error) {
            proposalExecutionResult.replaceChildren();
            addText(proposalExecutionResult, "h4", "Execution unavailable");
            addText(proposalExecutionResult, "p", error.message);
        } finally {
            runApprovedProposalsButton.textContent = "Run approved proposals";
            renderTestProposals(latestReport || {});
        }
    });

    refreshButton.addEventListener("click", async () => {
        if (!latestReport) return;
        refreshButton.disabled = true;
        refreshButton.textContent = "Refreshing ranking...";
        try {
            renderReport(await postJson("/api/project/analyze", {
                session_id: latestReport.session_id,
                budget: Number(budgetControl.value),
            }));
        } catch (error) {
            reportMessage.textContent = error.message;
        } finally {
            refreshButton.disabled = false;
            refreshButton.textContent = "Refresh ranking with collected evidence";
        }
    });

    document.getElementById("newAnalysisButton").addEventListener("click", () => {
        window.location.assign("/");
    });

    compareApprovedProposalsButton.addEventListener("click", async () => {
        if (!latestReport || !latestReport.baseline_available) return;
        const approved = latestReport.proposed_tests.filter((proposal) => ["APPROVED", "EXECUTED"].includes(proposal.status));
        if (!approved.length) return;
        compareApprovedProposalsButton.disabled = true;
        compareApprovedProposalsButton.textContent = "Comparing approved proposals...";
        proposalComparisonResult.classList.remove("hidden");
        proposalComparisonResult.replaceChildren();
        addText(
            proposalComparisonResult,
            "p",
            "The same approved generated tests are running against baseline and modified projects in separate network-disabled Docker containers.",
        );
        try {
            const result = await postJson("/api/project/compare-test-proposals", {
                session_id: latestReport.session_id,
                proposal_ids: approved.map((proposal) => proposal.test_id),
            });
            latestReport.proposal_comparison = result;
            renderProposalComparison(result);
            latestReport = await getJson(`/api/project/report/${encodeURIComponent(latestReport.session_id)}`);
            renderTestProposals(latestReport);
            renderProposalComparison(latestReport.proposal_comparison || result);
        } catch (error) {
            proposalComparisonResult.replaceChildren();
            addText(proposalComparisonResult, "h4", "Comparison unavailable");
            addText(proposalComparisonResult, "p", error.message);
        } finally {
            compareApprovedProposalsButton.textContent = "Compare approved proposals against baseline";
            renderTestProposals(latestReport || {});
        }
    });
});
