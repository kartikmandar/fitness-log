"use strict";

(() => {
  const common = ["resistance_band", "band_anchor", "dumbbell", "kettlebell", "pullup_bar", "stable_support",
    "chair", "wall", "mat", "towel", "jump_rope", "flat_bench"];
  const names = {
    band_anchor: "Secure band anchor", bodyweight: "Bodyweight", bosu_ball: "BOSU ball",
    cable: "Cable machine", ez_bar: "EZ curl bar", kickboard: "Swim kickboard", machine: "Gym machine", pullup_bar: "Pull-up bar",
    stable_support: "Stable support (table, counter, or rail)", stretch_strap: "Stretch strap or equivalent", swiss_ball: "Swiss ball"
  };
  const equipmentName = (key) => {
    const words = key.replaceAll("_", " ");
    return Object.hasOwn(names, key) ? names[key] : words[0].toUpperCase() + words.slice(1);
  };
  const spell = (value) => value.toLocaleLowerCase().replace(/[-_]+/g, " ");

  function supports(exercise, profile) {
    if (!profile) return true;
    if (!exercise || exercise.archived) return false;
    const required = (exercise.equipment ?? []).filter((key) => key !== "bodyweight");
    if (!required.length) return exercise.equipmentGroup === "bodyweight";
    return required.every((key) => key !== "other" && profile.equipment.includes(key));
  }

  const content = document.getElementById("equipment-profiles-content");
  const feedback = document.getElementById("equipment-profiles-status");
  const reload = document.getElementById("reload-equipment-profiles");
  let saved;
  let draft;
  let busy = false;
  let updateChoices;

  function node(tag, className = "", text = "") {
    const item = document.createElement(tag);
    if (className) item.className = className;
    if (text) item.textContent = text;
    return item;
  }

  function button(label, action, className = "button") {
    const item = node("button", className, label);
    item.type = "button";
    item.addEventListener("click", action);
    return item;
  }

  function currentProfile() {
    return saved?.profiles.find(({ id }) => id === saved.activeId);
  }

  function showMessage(message, retry = false) {
    feedback.textContent = message;
    reload.hidden = !retry;
  }

  function accept(snapshot) {
    if (!Number.isSafeInteger(snapshot.revision) || snapshot.revision < 0 || !Array.isArray(snapshot.profiles)) {
      throw new Error("Invalid equipment profiles.");
    }
    const changed = saved?.revision !== snapshot.revision;
    saved = snapshot;
    if (changed) window.dispatchEvent(new CustomEvent("fitness:equipment-changed"));
  }

  async function request(options) {
    return fetch("./api/equipment-profiles", {
      credentials: "same-origin", cache: "no-store", signal: AbortSignal.timeout?.(12_000), ...options
    });
  }

  function setBusy(value) {
    busy = value;
    content.inert = value;
    reload.disabled = value;
  }

  async function refresh(force = false) {
    if (!content || busy || (draft && !force)) return;
    const focused = document.activeElement;
    setBusy(true);
    if (!saved) showMessage("Loading equipment profiles…");
    let redraw = false;
    try {
      const response = await request();
      if (!response.ok) throw new Error("Profiles unavailable.");
      const result = await response.json();
      const changed = result.revision !== saved?.revision;
      accept(result);
      if (force) draft = undefined;
      redraw = force || changed;
      if (force || changed || !reload.hidden) showMessage("");
    } catch {
      showMessage("Couldn’t load your saved profiles.", true);
    } finally {
      setBusy(false);
      if (redraw) render(force ? "equipment-profile-add" : focused?.id);
      else if (document.activeElement === document.body) focused?.focus({ preventScroll: true });
    }
  }

  async function write(profiles, activeId, message, focus) {
    if (busy) return;
    const focused = document.activeElement;
    setBusy(true);
    showMessage("Saving equipment profiles…");
    let finished = false;
    try {
      const response = await request({ method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ revision: saved.revision, profiles, activeId }) });
      if (response.status === 409) {
        showMessage("The profiles changed on another device. Reload the saved profiles to review them.", true);
        return;
      }
      if (!response.ok) throw new Error("Profiles could not be saved.");
      accept(await response.json());
      draft = undefined;
      showMessage(message);
      finished = true;
    } catch {
      showMessage("Couldn’t save your profiles. Try again.");
    } finally {
      setBusy(false);
      if (finished) render(focus);
      else if (document.activeElement === document.body) focused?.focus({ preventScroll: true });
    }
  }

  function beginEdit(profile) {
    draft = { id: profile?.id, name: profile?.name ?? "", equipment: new Set(profile?.equipment) };
    showMessage("");
    render("equipment-profile-name");
  }

  function editor() {
    const form = node("form", "equipment-editor");
    const name = node("input");
    name.id = "equipment-profile-name";
    name.type = "text";
    name.maxLength = 60;
    name.required = true;
    name.value = draft.name;
    name.setAttribute("placeholder", "Home, gym, or travel");
    name.addEventListener("input", () => { draft.name = name.value; name.setCustomValidity(""); });
    const nameLabel = node("label", "", "Profile name");
    nameLabel.append(name);

    const field = node("fieldset", "equipment-choices");
    field.append(node("legend", "", "Available equipment"));
    const search = node("input");
    search.type = "search";
    search.maxLength = 60;
    search.placeholder = "Search all equipment";
    search.setAttribute("aria-label", "Search equipment options");
    const choices = node("div", "equipment-options");
    choices.id = "equipment-options";
    const selected = node("p", "hint equipment-selected");
    selected.setAttribute("aria-live", "polite");
    let all = false;
    const more = button("Show all equipment", () => { all = !all; drawChoices(); }, "button quiet");
    more.setAttribute("aria-controls", choices.id);

    function showSelected() {
      const labels = [...draft.equipment].map(equipmentName).sort((a, b) => a.localeCompare(b));
      selected.textContent = labels.length ? labels.join(" · ") : "Bodyweight only";
    }

    function drawChoices() {
      const terms = spell(search.value.trim()).split(/\s+/).filter(Boolean);
      const actual = window.FitnessLibrary?.equipmentOptions?.() ?? [];
      const expanded = [...new Set([...common, ...actual, ...draft.equipment])].filter((key) => !["bodyweight", "other"].includes(key));
      const options = terms.length ? expanded.filter((key) => terms.every((part) =>
        spell(`${key} ${equipmentName(key)}`).includes(part))) : all ? expanded : [...new Set([...common, ...draft.equipment])];
      options.sort((a, b) => equipmentName(a).localeCompare(equipmentName(b)));
      more.hidden = terms.length > 0 || expanded.length <= common.length;
      more.textContent = all ? "Show common equipment" : "Show all equipment";
      more.setAttribute("aria-expanded", String(all));
      choices.replaceChildren();
      for (const key of options) {
        const label = node("label", "checkbox-label");
        const checkbox = node("input");
        checkbox.type = "checkbox";
        checkbox.value = key;
        checkbox.checked = draft.equipment.has(key);
        checkbox.addEventListener("change", () => {
          if (checkbox.checked) draft.equipment.add(key);
          else draft.equipment.delete(key);
          showSelected();
        });
        label.append(checkbox, node("span", "", equipmentName(key)));
        choices.append(label);
      }
      if (!options.length) choices.append(node("p", "hint", "No matching equipment."));
    }

    updateChoices = drawChoices;
    search.addEventListener("input", drawChoices);
    drawChoices();
    showSelected();
    field.append(selected, search, choices, more);
    const actions = node("div", "equipment-actions");
    const save = node("button", "button primary", "Save profile");
    save.type = "submit";
    const cancel = button("Cancel", () => {
      const id = draft.id;
      draft = undefined;
      showMessage("");
      render(id ? `equipment-edit-${id}` : "equipment-profile-add");
    }, "button quiet");
    actions.append(save, cancel);
    if (draft.id) actions.append(button("Remove profile", () => {
      const id = draft.id;
      const existing = saved.profiles.find((item) => item.id === id);
      if (!window.confirm(`Remove the equipment profile “${existing.name}”?`)) return;
      write(saved.profiles.filter((item) => item.id !== id), saved.activeId === id ? null : saved.activeId,
        "Equipment profile removed.", "equipment-profile-add");
    }, "button quiet equipment-remove"));
    form.append(nameLabel, field, actions);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (busy) return;
      const value = draft.name.trim();
      if (!value) {
        name.setCustomValidity("Enter a profile name.");
        form.reportValidity();
        return;
      }
      const id = draft.id ?? `gear-${Array.from(crypto.getRandomValues(new Uint8Array(12)), (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
      const profile = { id, name: value, equipment: [...draft.equipment] };
      const profiles = saved.profiles.map((item) => item.id === id ? profile : item);
      if (!draft.id) profiles.push(profile);
      const activeId = saved.profiles.length ? saved.activeId : id;
      write(profiles, activeId, "Equipment profile saved.", `equipment-edit-${id}`);
    });
    return form;
  }

  function render(focus) {
    updateChoices = undefined;
    content.replaceChildren();
    if (!saved) return;
    if (draft) content.append(editor());
    else {
      const list = node("ul", "equipment-profile-list");
      for (const { id, name, equipment } of saved.profiles) {
        const row = node("li");
        const label = node("div", "equipment-profile-label");
        label.append(node("strong", "", name), node("small", "hint", equipment.length ?
          `${equipment.length} ${equipment.length === 1 ? "item" : "items"}` : "Bodyweight only"));
        const edit = button("Edit", () => beginEdit(saved.profiles.find((item) => item.id === id)), "button quiet");
        edit.id = `equipment-edit-${id}`;
        edit.setAttribute("aria-label", `Edit equipment profile ${name}`);
        const actions = node("div", "equipment-actions");
        if (saved.activeId === id) actions.append(node("span", "equipment-active", "In use"));
        else {
          const use = button("Use", () => write(saved.profiles, id, `Using ${name} in Library.`, edit.id));
          use.setAttribute("aria-label", `Use equipment profile ${name}`);
          actions.append(use);
        }
        actions.append(edit);
        row.append(label, actions);
        list.append(row);
      }
      if (list.childElementCount) content.append(list);
      const actions = node("div", "equipment-actions");
      const add = button("Add profile", () => beginEdit());
      add.id = "equipment-profile-add";
      add.disabled = saved.profiles.length >= 8;
      actions.append(add);
      if (saved.activeId) actions.append(button("Clear active profile", () =>
        write(saved.profiles, null, "No equipment profile is active.", add.id), "button quiet"));
      content.append(actions);
    }
    if (focus) document.getElementById(focus)?.focus({ preventScroll: true });
  }

  reload?.addEventListener("click", () => {
    if (!draft || window.confirm("Discard the open draft and reload your profiles?")) refresh(true);
  });
  window.addEventListener("fitness:plan-changed", () => updateChoices?.());
  window.FitnessEquipmentProfiles = { refresh, currentProfile, supports, hasPendingChanges: () => busy || Boolean(draft) };
})();
