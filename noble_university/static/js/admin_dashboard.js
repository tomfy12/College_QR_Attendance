document.addEventListener("DOMContentLoaded", function () {
    const shell = document.getElementById("admin-dashboard-shell");
    const collapseBtn = document.getElementById("admin-sidebar-toggle");
    const SIDEBAR_KEY = "nu_admin_sidebar_collapsed";

    if (shell && collapseBtn) {
        try {
            if (sessionStorage.getItem(SIDEBAR_KEY) === "true") {
                shell.classList.add("admin-sidebar-collapsed");
                collapseBtn.setAttribute("aria-expanded", "false");
            }
        } catch (err) {
            // Ignore sessionStorage restrictions
        }

        collapseBtn.addEventListener("click", function () {
            const collapsed = shell.classList.toggle("admin-sidebar-collapsed");
            collapseBtn.setAttribute("aria-expanded", collapsed ? "false" : "true");
            try {
                sessionStorage.setItem(SIDEBAR_KEY, collapsed ? "true" : "false");
            } catch (err) {
                // Ignore sessionStorage restrictions
            }
        });
    }

    // Shared confirmation modal for destructive/state-changing POST actions
    const modalEl = document.getElementById("adminConfirmModal");
    const modalMessage = document.getElementById("adminConfirmMessage");
    const modalConfirmBtn = document.getElementById("adminConfirmSubmit");
    let pendingForm = null;

    if (modalEl && modalMessage && modalConfirmBtn && window.bootstrap) {
        const confirmModal = new window.bootstrap.Modal(modalEl);

        document.addEventListener("click", function (event) {
            const trigger = event.target.closest("[data-confirm-form]");
            if (!trigger) {
                return;
            }
            const form = trigger.closest("form");
            if (!form) {
                return;
            }
            event.preventDefault();
            pendingForm = form;
            modalMessage.textContent =
                trigger.getAttribute("data-confirm-message") ||
                "Are you sure you want to proceed with this action?";
            confirmModal.show();
        });

        modalConfirmBtn.addEventListener("click", function () {
            if (pendingForm) {
                const formToSubmit = pendingForm;
                pendingForm = null;
                confirmModal.hide();
                formToSubmit.submit();
            }
        });
    }
});
