document.addEventListener("DOMContentLoaded", async () => {
    const email = document.getElementById("accountEmail");
    const logout = document.getElementById("logoutButton");
    const next = `${window.location.pathname}${window.location.search}`;
    const loginUrl = `/login?next=${encodeURIComponent(next)}`;

    try {
        const response = await fetch("/api/auth/me");
        if (response.status === 401) {
            window.location.replace(loginUrl);
            return;
        }
        if (!response.ok) {
            throw new Error(`Session check failed with HTTP ${response.status}.`);
        }
        const { user } = await response.json();
        email.textContent = user.email;
        email.hidden = false;
        logout.hidden = false;
    } catch (error) {
        console.error("Could not verify the ChangeEcho session.", error);
        email.textContent = "Session check unavailable";
        email.hidden = false;
    }

    logout.addEventListener("click", async () => {
        logout.disabled = true;
        try {
            const response = await fetch("/api/auth/logout", { method: "POST" });
            if (!response.ok) {
                throw new Error(`Sign out failed with HTTP ${response.status}.`);
            }
            window.location.assign("/login");
        } catch (error) {
            console.error("Could not sign out of ChangeEcho.", error);
            logout.textContent = "Sign out failed";
            logout.disabled = false;
        }
    });
});

window.changeEchoHandleUnauthorized = (response) => {
    if (response.status === 401) {
        const next = `${window.location.pathname}${window.location.search}`;
        window.location.assign(`/login?next=${encodeURIComponent(next)}`);
    }
    return response;
};
