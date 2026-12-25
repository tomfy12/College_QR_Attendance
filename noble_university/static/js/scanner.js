document.addEventListener("DOMContentLoaded", function () {
    const card = document.getElementById("qr-scanner-card");
    if (!card) {
        return;
    }

    const scanUrl = card.getAttribute("data-scan-url");
    const feedbackEl = document.getElementById("qr-scan-feedback");
    const startBtn = document.getElementById("start-scan-btn");
    const stopBtn = document.getElementById("stop-scan-btn");
    const manualForm = document.getElementById("manual-qr-form");
    const manualInput = document.getElementById("manual-session-code");
    const csrfInput = document.querySelector("#manual-qr-form input[name='csrfmiddlewaretoken']");

    let html5Scanner = null;
    let isScanning = false;
    let isSubmitting = false;

    function showFeedback(type, message) {
        feedbackEl.className = "alert small mb-3";
        if (type === "success") {
            feedbackEl.classList.add("alert-success");
        } else if (type === "info") {
            feedbackEl.classList.add("alert-info");
        } else {
            feedbackEl.classList.add("alert-danger");
        }
        feedbackEl.textContent = message;
    }

    async function stopScanner() {
        if (html5Scanner && isScanning) {
            try {
                await html5Scanner.stop();
                await html5Scanner.clear();
            } catch (err) {
                // Ignore stop errors if camera stream already ended
            }
        }
        isScanning = false;
        stopBtn.classList.add("d-none");
        startBtn.disabled = false;
    }

    async function submitAttendance(payload, emptyMessage) {
        if (isSubmitting) {
            return;
        }
        const value = (payload.token || payload.session_code || "").trim();
        if (!value) {
            showFeedback("error", emptyMessage);
            return;
        }

        isSubmitting = true;
        try {
            const response = await fetch(scanUrl, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrfInput ? csrfInput.value : "",
                },
                body: JSON.stringify(payload),
            });
            const data = await response.json();
            showFeedback(data.status || "error", data.message || "Unable to mark attendance.");

            if (response.status === 201) {
                setTimeout(function () {
                    window.location.reload();
                }, 1200);
            }
        } catch (err) {
            showFeedback("error", "Network error while submitting attendance.");
        } finally {
            isSubmitting = false;
        }
    }

    startBtn.addEventListener("click", async function () {
        if (typeof Html5Qrcode === "undefined") {
            showFeedback("error", "Camera QR scanner library failed to load. Enter the Session Code below.");
            return;
        }

        if (isScanning) {
            return;
        }

        html5Scanner = new Html5Qrcode("qr-reader");
        startBtn.disabled = true;
        stopBtn.classList.remove("d-none");

        try {
            await html5Scanner.start(
                { facingMode: "environment" },
                { fps: 10, qrbox: { width: 220, height: 220 } },
                async function (decodedText) {
                    await stopScanner();
                    await submitAttendance(
                        { token: decodedText },
                        "Scanned QR code is empty."
                    );
                },
                function () {
                    // Ignore per-frame scan misses
                }
            );
            isScanning = true;
        } catch (err) {
            startBtn.disabled = false;
            stopBtn.classList.add("d-none");
            showFeedback("error", "Could not access device camera. Allow camera permission or enter the Session Code below.");
        }
    });

    stopBtn.addEventListener("click", function () {
        stopScanner();
    });

    manualForm.addEventListener("submit", function (event) {
        event.preventDefault();
        submitAttendance(
            { session_code: manualInput ? manualInput.value : "" },
            "Please enter the Session Code shown by your faculty."
        );
    });
});
