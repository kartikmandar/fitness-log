"use strict";

(() => {
  const maximumRoutines = 32;
  const minimumDate = "1901-01-01";
  const maximumDate = "9999-12-31";
  const previews = new WeakMap();
  let editorOpen = false;

  function element(tag, value = "", className = "") {
    const node = document.createElement(tag);
    node.textContent = value;
    node.className = className;
    return node;
  }

  function button(value, listener, className = "button quiet") {
    const control = element("button", value, className);
    control.type = "button";
    control.addEventListener("click", listener);
    return control;
  }

  function label(value, control) {
    const node = element("label", value);
    node.append(control);
    return node;
  }

  function routineName(name) {
    return name.trim() || "Untitled routine";
  }

  function sameOrder(left, right) {
    return left.length === right.length && left.every((id, index) => id === right[index]);
  }

  function sameRotation(left, right) {
    if (!left || !right) return left === right;
    return left.startDate === right.startDate && sameOrder(left.routineIds, right.routineIds);
  }

  function validDate(value) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value < minimumDate || value > maximumDate) return false;
    const day = new Date(`${value}T00:00:00Z`);
    return Number.isFinite(day.getTime()) && day.toISOString().slice(0, 10) === value;
  }

  function resetPreview(state, rotation) {
    state.startDate = rotation?.startDate ?? window.FitnessLog.today();
    state.routineIds = [...(rotation?.routineIds ?? [])];
  }

  function getPreview(draft) {
    const rotation = draft.rotation ?? null;
    if (!previews.has(draft)) {
      const state = { original: rotation, staged: rotation, selectedRoutine: "" };
      resetPreview(state, rotation);
      previews.set(draft, state);
    }
    const state = previews.get(draft);
    if (state.staged !== rotation) {
      if (sameRotation(state, state.staged)) resetPreview(state, rotation);
      state.staged = rotation;
    }
    return state;
  }

  function render(container, options) {
    const { draft, edit, randomId } = options;
    const rotation = draft.rotation ?? null;
    const preview = getPreview(draft);
    const routines = new Map(draft.routines.map(({ id, name }) => [id, routineName(name)]));
    preview.routineIds = preview.routineIds.filter((id) => routines.has(id));

    function focus(id) {
      document.getElementById(id)?.focus({ preventScroll: true });
    }

    function refresh(id) {
      editorOpen = editor.open;
      render(container, options);
      focus(id);
    }

    const editor = element("details", "", "rotation-editor");
    editor.open = editorOpen;
    const summary = element("summary", "Routine rotation");
    summary.id = "rotation-summary";
    editor.addEventListener("toggle", () => {
      if (!editor.isConnected) return;
      editorOpen = editor.open;
      if (editorOpen && draft.routines.some(({ id, name }) => routines.get(id) !== routineName(name))) refresh(summary.id);
    });
    const content = element("div", "", "rotation-editor-content");
    const overview = element("p", "In Workouts, choose Mark rotation complete, then Save day to advance. The order repeats after the last routine. One-off changes and multi-week programs take priority.", "hint");
    const status = element("p", "", "rotation-editor-status");
    status.setAttribute("role", "status");
    const stagedChange = !sameRotation(rotation, preview.original);
    const saveLink = element("a", "Go to Save routine plan", "rotation-editor-save-link");
    saveLink.href = "#library-save-plan";
    saveLink.hidden = !stagedChange;
    saveLink.addEventListener("click", (event) => {
      const save = document.getElementById("library-save-plan");
      if (!save) return;
      event.preventDefault();
      save.focus();
      save.scrollIntoView({ block: "nearest" });
    });
    if (rotation) {
      const format = window.FitnessLog.formatDate(rotation.startDate);
      const count = rotation.routineIds.length;
      const schedule = `Starts ${format} · ${count} ${count === 1 ? "entry" : "entries"}`;
      status.textContent = stagedChange ? `${schedule} · save to apply` : schedule;
    } else {
      status.textContent = preview.original ? "The rotation will stop when you save the routine plan." : "No rotation scheduled";
    }
    content.append(overview, status);
    editor.append(summary, content);
    const previous = container.querySelector(":scope > .rotation-editor");
    if (previous) previous.replaceWith(editor);
    else container.append(editor);

    if (!routines.size) {
      content.append(element("p", "Create a routine in the builder to add it to a rotation.", "hint"), saveLink);
      return;
    }

    const list = element("ol", "", "rotation-editor-order");
    list.setAttribute("aria-label", "Routine order");
    const picker = element("select");
    picker.id = "rotation-routine";
    picker.add(new Option("Choose a routine", ""));
    for (const [id, name] of routines) picker.add(new Option(name, id));
    picker.value = routines.has(preview.selectedRoutine) ? preview.selectedRoutine : "";

    for (const [index, id] of preview.routineIds.entries()) {
      const row = element("li");
      const name = routines.get(id);
      const description = `routine ${index + 1}, ${name}`;
      const actions = element("div", "", "rotation-editor-item-actions");
      for (const [direction, offset, icon] of [["up", -1, "↑"], ["down", 1, "↓"]]) {
        const destination = index + offset;
        const move = button(icon, () => {
          const ids = preview.routineIds;
          [ids[index], ids[destination]] = [ids[destination], ids[index]];
          const canContinue = destination + offset >= 0 && destination + offset < ids.length;
          const opposite = offset < 0 ? "down" : "up";
          refresh(`rotation-${canContinue ? direction : opposite}-${destination}`);
        });
        move.id = `rotation-${direction}-${index}`;
        move.disabled = destination < 0 || destination >= preview.routineIds.length;
        move.setAttribute("aria-label", `Move ${description} ${direction}`);
        actions.append(move);
      }
      const remove = button("Remove", () => {
        preview.routineIds.splice(index, 1);
        const nextPosition = Math.min(index, preview.routineIds.length - 1);
        refresh(nextPosition < 0 ? picker.id : `rotation-remove-${nextPosition}`);
      });
      remove.id = `rotation-remove-${index}`;
      remove.setAttribute("aria-label", `Remove ${description}`);
      actions.append(remove);
      const entry = element("div", "", "rotation-editor-entry");
      entry.append(element("span", name), actions);
      row.append(entry);
      list.append(row);
    }
    if (preview.routineIds.length) content.append(list);

    const add = button("Add routine", () => {
      if (!routines.has(picker.value) || preview.routineIds.length >= maximumRoutines) return;
      preview.routineIds.push(picker.value);
      refresh(picker.id);
    }, "button");
    add.id = "rotation-add";
    add.disabled = !picker.value || preview.routineIds.length >= maximumRoutines;
    picker.addEventListener("change", () => {
      preview.selectedRoutine = picker.value;
      add.disabled = !picker.value || preview.routineIds.length >= maximumRoutines;
    });
    const routineRow = element("div", "", "rotation-editor-toolbar");
    routineRow.append(label("Routine to add", picker), add);
    content.append(routineRow);
    if (preview.routineIds.length >= maximumRoutines) {
      content.append(element("p", `A rotation can contain up to ${maximumRoutines} entries.`, "hint"));
    }

    const start = element("input");
    start.type = "date";
    start.id = "rotation-start";
    start.value = preview.startDate;
    const feedback = element("p", "", "hint rotation-editor-feedback");
    feedback.id = "rotation-feedback";
    feedback.setAttribute("aria-live", "polite");
    start.setAttribute("aria-describedby", feedback.id);
    const apply = button(rotation ? "Apply changes" : "Apply rotation", () => {
      if (apply.disabled) return;
      const id = sameRotation(preview, preview.original) ? preview.original.id : randomId("rotation");
      draft.rotation = { id, startDate: preview.startDate, routineIds: [...preview.routineIds] };
      preview.staged = draft.rotation;
      editorOpen = editor.open;
      edit({ redraw: true, focus: "rotation-stop" });
    }, "button");
    apply.id = "rotation-apply";
    const reset = button("Reset preview", () => {
      resetPreview(preview, rotation);
      refresh(start.id);
    });
    reset.id = "rotation-reset";
    const stop = button("Stop rotation", () => {
      draft.rotation = null;
      preview.staged = null;
      editorOpen = editor.open;
      edit({ redraw: true, focus: start.id });
    });
    stop.id = "rotation-stop";

    function updateActions() {
      const valid = validDate(preview.startDate);
      const hasRoutines = preview.routineIds.length > 0;
      const unchanged = sameRotation(preview, rotation);
      apply.disabled = !valid || !hasRoutines || unchanged;
      reset.hidden = unchanged || (!rotation && !hasRoutines && preview.startDate === window.FitnessLog.today());
      let message = "Choose a valid start date from 1901 through 9999.";
      if (valid && !hasRoutines) message = "Add at least one routine to set up a rotation.";
      else if (valid && !unchanged) message = rotation
        ? "Changing the order or start date restarts at the first routine. Apply your changes, then save the routine plan."
        : "Apply the rotation, then save the routine plan.";
      else if (valid) message = "";
      if (feedback.textContent !== message) feedback.textContent = message;
    }

    start.addEventListener("input", () => {
      preview.startDate = start.value;
      updateActions();
    });
    const scheduleRow = element("div", "", "rotation-editor-toolbar");
    scheduleRow.append(label("Start date", start), apply, reset);
    if (rotation) scheduleRow.append(stop);
    content.append(scheduleRow, feedback, saveLink);
    updateActions();
  }

  window.FitnessRotationEditor = { render };
})();
