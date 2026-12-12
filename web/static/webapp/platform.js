// SUPA UI behaviour: progressive enhancement only, no secrets or app logic.
(function () {
  "use strict";

  // Theme choice is shared across the public, login, tenant, and platform pages.
  document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
    function syncThemeControl() {
      var isDark = document.documentElement.dataset.theme === "dark";
      button.setAttribute("aria-pressed", isDark ? "true" : "false");
      button.setAttribute("aria-label", isDark ? "Aktifkan tema terang" : "Aktifkan tema gelap");
      button.textContent = isDark ? "☀" : "☾";
    }
    syncThemeControl();
    button.addEventListener("click", function () {
      var isDark = document.documentElement.dataset.theme !== "dark";
      document.documentElement.dataset.theme = isDark ? "dark" : "light";
      try {
        window.localStorage.setItem("supa-theme", isDark ? "dark" : "light");
      } catch (error) {}
      syncThemeControl();
    });
  });

  // Collapsible sidebar (desktop). Preference stored locally; non-sensitive.
  var shell = document.getElementById("app-shell");
  var toggle = document.querySelector("[data-sidebar-toggle]");
  if (shell && toggle) {
    try {
      if (window.localStorage.getItem("supa-sidebar") === "collapsed") {
        shell.classList.add("sidebar-collapsed");
        toggle.setAttribute("aria-expanded", "false");
      }
    } catch (e) {}
    toggle.addEventListener("click", function () {
      var collapsed = shell.classList.toggle("sidebar-collapsed");
      toggle.setAttribute("aria-expanded", collapsed ? "false" : "true");
      try {
        window.localStorage.setItem("supa-sidebar", collapsed ? "collapsed" : "expanded");
      } catch (e) {}
    });
  }

  // Show/hide password.
  document.querySelectorAll("[data-password-toggle]").forEach(function (button) {
    button.addEventListener("click", function () {
      var field = button.parentElement.querySelector("input");
      if (!field) return;
      var show = field.type === "password";
      field.type = show ? "text" : "password";
      button.textContent = show ? "Sembunyi" : "Lihat";
      button.setAttribute("aria-pressed", show ? "true" : "false");
      button.setAttribute("aria-label", show ? "Sembunyikan kata sandi" : "Tampilkan kata sandi");
    });
  });

  // Login submit loading state.
  document.querySelectorAll("form[data-login-form]").forEach(function (form) {
    form.addEventListener("submit", function () {
      var button = form.querySelector("[data-submit-button]");
      var label = form.querySelector("[data-submit-label]");
      if (button) button.disabled = true;
      if (label) label.textContent = "Memproses…";
    });
  });

  // Confirmation dialogs for destructive/sensitive forms.
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (!window.confirm(form.getAttribute("data-confirm"))) {
        event.preventDefault();
      }
    });
  });

  // Enrollment expiry countdown.
  function renderCountdowns() {
    document.querySelectorAll("[data-countdown]").forEach(function (node) {
      var target = new Date(node.getAttribute("data-countdown")).getTime();
      if (Number.isNaN(target)) return;
      var remaining = Math.max(0, Math.floor((target - Date.now()) / 1000));
      if (remaining === 0) {
        node.textContent = "Kedaluwarsa";
        node.classList.add("is-expired");
        return;
      }
      var minutes = Math.floor(remaining / 60);
      var seconds = remaining % 60;
      node.textContent = "Kedaluwarsa dalam " + minutes + "m " + (seconds < 10 ? "0" : "") + seconds + "s";
    });
  }
  if (document.querySelector("[data-countdown]")) {
    renderCountdowns();
    window.setInterval(renderCountdowns, 1000);
  }
})();