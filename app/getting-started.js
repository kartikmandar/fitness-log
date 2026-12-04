"use strict";

(() => {
  const actions = [
    ["starter", "Browse starter plans"],
    ["routine", "Create a routine"],
    ["history", "Import workout history"],
    ["equipment", "Set up equipment"]
  ];

  function button(label, className) {
    const control = document.createElement("button");
    control.type = "button";
    control.className = className;
    control.textContent = label;
    return control;
  }

  function mount(root, { open, dismiss, restoreFocus }) {
    root.hidden = true;
    root.classList.add("card", "getting-started");
    const title = document.createElement("h2");
    title.id = `${root.id || "getting-started"}-title`;
    title.textContent = "Get started";
    root.setAttribute("role", "region");
    root.setAttribute("aria-labelledby", title.id);

    const heading = document.createElement("div");
    heading.className = "getting-started-heading";
    const hide = button("Dismiss", "button quiet getting-started-dismiss");
    hide.setAttribute("aria-label", "Dismiss getting started");
    heading.append(title, hide);

    const shortcuts = document.createElement("div");
    shortcuts.className = "getting-started-actions";
    for (const [action, label] of actions) {
      const control = button(label, "button getting-started-action");
      control.dataset.action = action;
      control.addEventListener("click", () => open(action));
      shortcuts.append(control);
    }

    const feedback = document.createElement("p");
    feedback.className = "getting-started-feedback hint";
    feedback.setAttribute("role", "status");
    root.replaceChildren(heading, shortcuts, feedback);

    let dismissing = false;
    hide.addEventListener("click", async () => {
      if (dismissing) return;
      dismissing = true;
      hide.setAttribute("aria-disabled", "true");
      feedback.textContent = "";
      try {
        await dismiss();
      } catch {
        if (!root.hidden) feedback.textContent = "Couldn’t save your preference. Try dismissing again.";
      } finally {
        dismissing = false;
        hide.removeAttribute("aria-disabled");
      }
    });

    return {
      update({ eligible, dismissed }) {
        const hidden = !eligible || dismissed === true;
        const restore = hidden && !root.hidden && root.contains(document.activeElement);
        root.hidden = hidden;
        if (hidden) feedback.textContent = "";
        if (restore) restoreFocus?.();
      }
    };
  }

  window.FitnessGettingStarted = { mount };
})();
