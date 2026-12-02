document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("intakeForm");
    const modeButtons = [...document.querySelectorAll(".mode-button")];
    const panels = [...document.querySelectorAll(".mode-panel")];
    const analyzeButton = document.getElementById("analyzeButton");
    const formMessage = document.getElementById("formMessage");
    let mode = "zip";

    function showMode(nextMode) {
        mode = nextMode;
        modeButtons.forEach((button) => {
            const active = button.dataset.mode === mode;
            button.classList.toggle("active", active);
            button.setAttribute("aria-selected", String(active));
        });
        panels.forEach((panel) => {
            const active = panel.dataset.panel === mode;
            panel.classList.toggle("hidden", !active);
            panel.hidden = !active;
        });
        formMessage.textContent = "";
    }

    modeButtons.forEach((button) => button.addEventListener("click", () => showMode(button.dataset.mode)));

    document.getElementById("diffFile").addEventListener("change", async (event) => {
        const file = event.target.files[0];
        if (file) document.getElementById("customDiff").value = await file.text();
    });

    async function fileToBase64(file) {
        const bytes = new Uint8Array(await file.arrayBuffer());
        let binary = "";
        const chunkSize = 0x8000;
        for (let offset = 0; offset < bytes.length; offset += chunkSize) {
            binary += String.fromCharCode(...bytes.subarray(offset, offset + chunkSize));
        }
        return btoa(binary);
    }

    async function postJson(url, payload) {
        const response = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        window.changeEchoHandleUnauthorized(response);
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "The request could not be completed.");
        return data;
    }

    function setBusy(busy, label) {
        analyzeButton.disabled = busy;
        analyzeButton.querySelector("span:first-child").textContent = busy ? label : "Analyze change";
    }

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        formMessage.textContent = "";
        setBusy(true, mode === "github" ? "Fetching repository..." : "Uploading project...");
        try {
            const budget = Number(document.getElementById("testBudget").value);
            let data;
            if (mode === "github") {
                const repositoryUrl = document.getElementById("repositoryUrl").value.trim();
                const headRef = document.getElementById("headRef").value.trim();
                if (!repositoryUrl || !headRef) throw new Error("Enter a public GitHub URL and the changed branch, tag, or commit.");
                data = await postJson("/api/intake/github", {
                    repository_url: repositoryUrl,
                    base_ref: document.getElementById("baseRef").value.trim() || "main",
                    head_ref: headRef,
                    budget,
                });
            } else {
                const projectFile = mode === "zip"
                    ? document.getElementById("changedZip").files[0]
                    : document.getElementById("diffProjectZip").files[0];
                if (!projectFile) throw new Error("Choose a ZIP archive containing the changed project.");
                const diffText = mode === "zip"
                    ? document.getElementById("zipDiff").value.trim()
                    : document.getElementById("customDiff").value.trim();
                const baselineFile = mode === "zip" ? document.getElementById("baselineZip").files[0] : null;
                if (mode === "diff" && !diffText) throw new Error("Paste a unified Git diff or choose a .diff / .patch file.");
                if (mode === "zip" && !baselineFile && !diffText) throw new Error("Add a baseline ZIP or paste a unified Git diff.");
                const payload = {
                    project_zip_base64: await fileToBase64(projectFile),
                    baseline_zip_base64: baselineFile ? await fileToBase64(baselineFile) : null,
                    diff_text: diffText || null,
                    project_name: projectFile.name.replace(/\.zip$/i, ""),
                    budget,
                };
                data = await postJson("/api/intake/zip", payload);
            }
            window.location.assign(`/report?session_id=${encodeURIComponent(data.session_id)}&budget=${budget}`);
        } catch (error) {
            formMessage.textContent = error.message || "Analysis failed. Check the supplied project and try again.";
        } finally {
            setBusy(false, "");
        }
    });
});
