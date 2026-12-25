document.addEventListener("DOMContentLoaded", function () {
    const toggleButtons = document.querySelectorAll(".password-toggle-btn");

    toggleButtons.forEach(function (button) {
        button.addEventListener("click", function () {
            const inputId = button.getAttribute("data-target");
            const input = document.getElementById(inputId);
            if (!input) {
                return;
            }

            const eyeIcon = button.querySelector(".icon-eye");
            const eyeOffIcon = button.querySelector(".icon-eye-off");
            const isHidden = input.type === "password";

            input.type = isHidden ? "text" : "password";
            button.setAttribute("aria-pressed", isHidden ? "true" : "false");
            button.setAttribute("aria-label", isHidden ? "Hide password" : "Show password");

            if (eyeIcon && eyeOffIcon) {
                eyeIcon.classList.toggle("d-none", isHidden);
                eyeOffIcon.classList.toggle("d-none", !isHidden);
            }
        });
    });
});
