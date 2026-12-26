document.addEventListener("DOMContentLoaded", function () {
    const STORAGE_KEY = "nu_welcome_intro_seen";
    const INTRO_DURATION_MS = 4000;
    const introSection = document.getElementById("welcome-intro");
    const portalSection = document.getElementById("portal-selection");
    const timerFill = document.getElementById("welcome-timer-fill");
    const getStartedBtn = document.getElementById("btn-get-started");
    const skipBtn = document.getElementById("btn-skip-intro");
    const replayBtn = document.getElementById("btn-replay-intro");

    if (!introSection || !portalSection) {
        return;
    }

    let autoTimer = null;

    function clearAutoTimer() {
        if (autoTimer) {
            clearTimeout(autoTimer);
            autoTimer = null;
        }
        introSection.classList.remove("intro-timer-running");
    }

    function isIntroSeen() {
        try {
            return sessionStorage.getItem(STORAGE_KEY) === "true";
        } catch (err) {
            return false;
        }
    }

    function showPortalSelection(markSeen) {
        clearAutoTimer();
        if (markSeen) {
            try {
                sessionStorage.setItem(STORAGE_KEY, "true");
            } catch (err) {
                // Ignore storage restrictions if disabled
            }
        }
        document.documentElement.classList.add("intro-seen");
        introSection.classList.add("welcome-hidden", "d-none");
        portalSection.classList.remove("welcome-hidden", "d-none");
    }

    function startVisibleCountdown() {
        clearAutoTimer();
        if (isIntroSeen()) {
            return;
        }
        if (document.visibilityState !== "visible") {
            return;
        }
        if (timerFill) {
            timerFill.style.animation = "none";
            void timerFill.offsetWidth;
            timerFill.style.animation = "";
        }
        introSection.classList.add("intro-timer-running");
        autoTimer = setTimeout(function () {
            showPortalSelection(true);
        }, INTRO_DURATION_MS);
    }

    function showIntro() {
        clearAutoTimer();
        try {
            sessionStorage.removeItem(STORAGE_KEY);
        } catch (err) {
            // Ignore storage errors
        }
        document.documentElement.classList.remove("intro-seen");
        portalSection.classList.add("welcome-hidden", "d-none");
        introSection.classList.remove("welcome-hidden", "d-none");

        if (document.readyState === "complete") {
            startVisibleCountdown();
        } else {
            window.addEventListener("load", startVisibleCountdown, { once: true });
        }
    }

    function syncInitialState() {
        if (isIntroSeen()) {
            showPortalSelection(false);
            return;
        }
        document.documentElement.classList.remove("intro-seen");
        portalSection.classList.add("welcome-hidden", "d-none");
        introSection.classList.remove("welcome-hidden", "d-none");

        if (document.readyState === "complete") {
            startVisibleCountdown();
        } else {
            window.addEventListener("load", startVisibleCountdown, { once: true });
        }
    }

    document.addEventListener("visibilitychange", function () {
        if (isIntroSeen()) {
            return;
        }
        if (document.visibilityState === "visible") {
            if (!autoTimer) {
                startVisibleCountdown();
            }
        } else {
            clearAutoTimer();
        }
    });

    window.addEventListener("pageshow", function (event) {
        if (event.persisted) {
            syncInitialState();
        }
    });

    if (getStartedBtn) {
        getStartedBtn.addEventListener("click", function () {
            showPortalSelection(true);
        });
    }
    if (skipBtn) {
        skipBtn.addEventListener("click", function () {
            showPortalSelection(true);
        });
    }
    if (replayBtn) {
        replayBtn.addEventListener("click", showIntro);
    }

    syncInitialState();
});
