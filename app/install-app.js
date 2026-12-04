"use strict";

((window, document) => {
  const section = document.getElementById("install-app-settings");
  if (!section) return;

  const instructions = document.getElementById("install-app-instructions");
  const { navigator } = window;
  const userAgent = navigator.userAgent;
  if (/(?:^|\s)FitnessLogiOS\/\d+(?:\.\d+)*(?=\s|$)/.test(userAgent)) {
    const canOpenBrowser = /(?:^|\s)FitnessLogBrowserHandoff\/1(?=\s|$)/.test(userAgent);
    section.hidden = instructions.hidden = false;
    instructions.textContent = canOpenBrowser
      ? "Open Fitness Log in your browser. In Safari, tap Share, then Add to Home Screen."
      : "Open your Fitness Log server address in Safari. Then tap Share, then Add to Home Screen.";
    if (canOpenBrowser) {
      const link = document.getElementById("install-app-open-browser");
      link.href = "fitnesslog://browser";
      link.parentElement.hidden = false;
    }
    return;
  }
  const button = document.getElementById("install-app-button");
  const status = document.getElementById("install-app-status");
  const standalone = window.matchMedia("(display-mode: standalone)");
  const mobileApple = /iPhone|iPad|iPod/.test(userAgent) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  let promptEvent;
  let awaitingChoice = false;
  let installed = false;

  function writeStatus(message) {
    status.textContent = message;
    status.hidden = !message;
  }

  function update() {
    section.hidden = installed || standalone.matches || navigator.standalone === true;
    button.hidden = !promptEvent && !awaitingChoice;
    button.disabled = awaitingChoice;
    instructions.hidden = !button.hidden;
    if (!window.isSecureContext) {
      instructions.textContent = "Open your Fitness Log HTTPS address in the browser to install it.";
    } else if (mobileApple) {
      instructions.textContent = "In Safari, tap Share, then Add to Home Screen. Leave Open as Web App on if shown.";
    } else if (/Android/.test(userAgent)) {
      instructions.textContent = "In your browser menu, choose Install app or Add to Home screen.";
    } else if (/Mac/.test(navigator.platform)) {
      instructions.textContent = "In Safari, choose File, then Add to Dock. Other browsers may show Install app in the address bar or menu.";
    } else {
      instructions.textContent = "Look for Install app in your browser’s address bar or menu.";
    }
  }

  window.addEventListener("beforeinstallprompt", (event) => {
    if (section.hidden || !window.isSecureContext || typeof event.prompt !== "function") return;
    event.preventDefault();
    promptEvent = event;
    writeStatus("");
    update();
  });
  window.addEventListener("appinstalled", () => {
    installed = true;
    promptEvent = undefined;
    if (section.contains(document.activeElement)) {
      document.getElementById("settings-title")?.focus({ preventScroll: true });
    }
    update();
  });
  standalone.addEventListener?.("change", update);
  window.addEventListener("pageshow", update);

  button.addEventListener("click", async () => {
    if (!promptEvent || awaitingChoice || section.hidden) return;
    const request = promptEvent;
    promptEvent = undefined;
    awaitingChoice = true;
    writeStatus("");
    update();
    try {
      await request.prompt();
      const { outcome } = await request.userChoice;
      if (outcome === "dismissed") writeStatus("Installation canceled.");
    } catch {
      writeStatus("The browser couldn’t open its install prompt.");
    } finally {
      awaitingChoice = false;
      update();
      if (button.hidden && !section.hidden && document.activeElement === button) {
        instructions.focus({ preventScroll: true });
      }
    }
  });
  update();
})(window, document);
