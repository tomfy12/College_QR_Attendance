document.addEventListener("DOMContentLoaded", function () {
    const STORAGE_KEY = "nu_welcome_intro_seen";
    const introSection = document.getElementById("welcome-intro");
    const portalSection = document.getElementById("portal-selection");
    const getStartedBtn = document.getElementById("btn-get-started");
    const skipBtn = document.getElementById("btn-skip-intro");
    const replayBtn = document.getElementById("btn-replay-intro");

    if (!introSection || !portalSection) {
        return;
    }

    let autoTimer = null;

    function showPortalSelection() {
        if (autoTimer) {
            clearTimeout(autoTimer);
            autoTimer = null;
        }
        try {
            sessionStorage.setItem(STORAGE_KEY, "true");
        } catch (err) {
            // Ignore storage restrictions if private browsing disables sessionStorage
        }
        document.documentElement.classList.add("intro-seen");
        introSection.classList.add("d-none");
        portalSection.classList.remove("d-none");
    }

    function showIntro() {
        try {
            sessionStorage.removeItem(STORAGE_KEY);
        } catch (err) {
            // Ignore storage errors
        }
        document.documentElement.classList.remove("intro-seen");
        portalSection.classList.add("d-none");
        introSection.classList.remove("d-none");

        if (autoTimer) {
            clearTimeout(autoTimer);
        }
        autoTimer = setTimeout(showPortalSelection, 4000);
    }

    let alreadySeen = false;
    try {
        alreadySeen = sessionStorage.getItem(STORAGE_KEY) === "true";
    } catch (err) {
        alreadySeen = false;
    }

    if (alreadySeen) {
        showPortalSelection();
    } else {
        autoTimer = setTimeout(showPortalSelection, 4000);
    }

    if (getStartedBtn) {
        getStartedBtn.addEventListener("click", showPortalSelection);
    }
    if (skipBtn) {
        skipBtn.addEventListener("click", showPortalSelection);
    }
    if (replayBtn) {
        replayBtn.addEventListener("click", showIntro);
    }
});
