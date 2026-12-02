document.addEventListener("DOMContentLoaded", async () => {
    const form = document.getElementById("loginForm");
    const email = document.getElementById("loginEmail");
    const password = document.getElementById("loginPassword");
    const confirmPasswordField = document.getElementById("confirmPasswordField");
    const confirmPassword = document.getElementById("confirmPassword");
    const signupInviteCodeField = document.getElementById("signupInviteCodeField");
    const signupInviteCode = document.getElementById("signupInviteCode");
    const togglePassword = document.getElementById("togglePassword");
    const message = document.getElementById("loginMessage");
    const title = document.getElementById("login-title");
    const subtitle = title.nextElementSibling;
    const submit = form.querySelector(".login-submit");
    const passwordHint = document.getElementById("passwordHint");
    const remember = form.elements.remember;
    const modes = {
        signin: document.getElementById("signInMode"),
        signup: document.getElementById("signUpMode"),
    };
    let mode = "signin";

    function destination() {
        const next = new URLSearchParams(window.location.search).get("next");
        return next && next.startsWith("/") && !next.startsWith("//") && next !== "/login"
            ? next
            : "/";
    }

    try {
        const response = await fetch("/api/auth/me");
        if (response.ok) {
            window.location.replace(destination());
            return;
        }
    } catch {
        message.textContent = "Could not connect to the ChangeEcho server. Try again.";
        message.classList.add("visible", "error");
    }

    function showMode(nextMode) {
        mode = nextMode;
        const signingUp = mode === "signup";
        modes.signin.classList.toggle("active", !signingUp);
        modes.signup.classList.toggle("active", signingUp);
        modes.signin.setAttribute("aria-selected", String(!signingUp));
        modes.signup.setAttribute("aria-selected", String(signingUp));
        title.textContent = signingUp ? "Create your account" : "Welcome back";
        subtitle.textContent = signingUp
            ? "Set up an account to access your ChangeEcho workspace."
            : "Sign in to continue to ChangeEcho.";
        submit.textContent = signingUp ? "Create account →" : "Sign in →";
        confirmPasswordField.hidden = !signingUp;
        signupInviteCodeField.hidden = !signingUp;
        confirmPassword.required = signingUp;
        confirmPassword.value = "";
        signupInviteCode.value = "";
        remember.closest(".remember-control").hidden = signingUp;
        password.autocomplete = signingUp ? "new-password" : "current-password";
        passwordHint.textContent = signingUp ? "At least 8 characters" : "";
        message.textContent = "";
        message.classList.remove("visible", "error");
    }

    modes.signin.addEventListener("click", () => showMode("signin"));
    modes.signup.addEventListener("click", () => showMode("signup"));
    showMode("signin");
    togglePassword.addEventListener("click", () => {
        const showing = password.type === "text";
        password.type = showing ? "password" : "text";
        togglePassword.textContent = showing ? "Show" : "Hide";
        togglePassword.setAttribute("aria-label", showing ? "Show password" : "Hide password");
    });

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        message.textContent = "";
        message.classList.remove("visible", "error");
        const signingUp = mode === "signup";
        if (signingUp && password.value !== confirmPassword.value) {
            message.textContent = "The passwords do not match.";
            message.classList.add("visible", "error");
            confirmPassword.focus();
            return;
        }

        submit.disabled = true;
        try {
            const response = await fetch(signingUp ? "/api/auth/signup" : "/api/auth/login", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    email: email.value,
                    password: password.value,
                    remember: !signingUp && remember.checked,
                    invite_code: signingUp ? signupInviteCode.value : "",
                }),
            });
            const result = await response.json();
            if (!response.ok) {
                throw new Error(result.detail || "Could not access your account.");
            }
            window.location.assign(destination());
        } catch (error) {
            message.textContent = error.message || "Could not connect to the ChangeEcho server. Try again.";
            message.classList.add("visible", "error");
        } finally {
            submit.disabled = false;
        }
    });
});
