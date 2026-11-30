// An eye button inside every password field: shows or hides what was typed.
// The labels come from the script tag (data-show / data-hide), translated by Django.
(function () {
  "use strict";
  var script = document.currentScript;
  var showLabel = (script && script.dataset.show) || "Show password";
  var hideLabel = (script && script.dataset.hide) || "Hide password";
  var EYE = '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
  var EYE_OFF = '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3l18 18"/><path d="M10.6 5.1A10.6 10.6 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4.1M6.6 6.6A17 17 0 0 0 2 12s3.6 7 10 7a10 10 0 0 0 5.4-1.6"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>';

  function addToggle(input) {
    if (input.dataset.passwordToggle) return;
    input.dataset.passwordToggle = "1";
    var wrap = document.createElement("span");
    wrap.className = "password-field";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    var button = document.createElement("button");
    button.type = "button";
    button.className = "password-toggle";
    if (input.id) button.setAttribute("aria-controls", input.id);
    function render() {
      var shown = input.type === "text";
      button.innerHTML = shown ? EYE_OFF : EYE;
      button.setAttribute("aria-label", shown ? hideLabel : showLabel);
      button.setAttribute("aria-pressed", shown ? "true" : "false");
      button.title = shown ? hideLabel : showLabel;
    }
    button.addEventListener("click", function () {
      input.type = input.type === "password" ? "text" : "password";
      render();
      input.focus();
    });
    // Never send the form with the password left visible in the field's type.
    if (input.form) input.form.addEventListener("submit", function () { input.type = "password"; });
    render();
    wrap.appendChild(button);
  }

  document.querySelectorAll('input[type="password"]').forEach(addToggle);
})();
