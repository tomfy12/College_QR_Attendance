(function () {
    if ("serviceWorker" in navigator) {
        window.addEventListener("load", function () {
            navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {
                // Ignore registration errors on unsupported contexts
            });
        });
    }
})();
