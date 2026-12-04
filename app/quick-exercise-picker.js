"use strict";

(() => {
  const maximumResults = 20;
  const equipmentGroups = {
    bodyweight: "Bodyweight", minimal_equipment: "Minimal equipment", full_gym: "Full gym"
  };
  let active;

  function node(tag, className = "", value = "") {
    const element = document.createElement(tag);
    element.className = className;
    element.textContent = value;
    return element;
  }

  function displayTag(tag) {
    const words = tag.replace(/[-_]+/g, " ").trim();
    return words ? words[0].toUpperCase() + words.slice(1) : "";
  }

  function tags(value) {
    return Array.isArray(value) ? value.filter((tag) => typeof tag === "string" && Boolean(tag.trim())) : [];
  }

  function describe(exercise) {
    const gear = [...new Set(tags(exercise.equipment).filter((tag) => !["bodyweight", "other"].includes(tag)).map(displayTag))];
    const taxonomy = window.FitnessProgressMuscles;
    const muscles = [...new Set(tags(exercise.primaryMuscles).map((tag) =>
      taxonomy?.muscleGroups?.[taxonomy.muscleGroup?.(tag)] ?? displayTag(tag)))];
    const group = Object.hasOwn(equipmentGroups, exercise.equipmentGroup) ? equipmentGroups[exercise.equipmentGroup] : "";
    return [gear.join(", ") || group, muscles.join(", ")].filter(Boolean).join(" · ");
  }

  function filterSelect(title, all, options) {
    const label = node("label", "quick-exercise-picker-search", title);
    const select = node("select");
    for (const [value, name] of [["", all], ...Object.entries(options)]) {
      const option = node("option", "", name);
      option.value = value;
      select.append(option);
    }
    label.append(select);
    return { label, select };
  }

  function filterCheckbox(title) {
    const label = node("label", "checkbox-label");
    const input = node("input");
    input.type = "checkbox";
    label.append(input, node("span", "", title));
    return { label, input };
  }

  function open({ opener, search, choose, title: heading = "Add an exercise", description = "", focusSearch = true, filters }) {
    if (active) {
      if (active.dialog.open) active.query.focus({ preventScroll: true });
      return active.dialog;
    }

    const dialog = node("dialog", "quick-exercise-picker");
    dialog.setAttribute("aria-labelledby", "quick-exercise-picker-title");
    const body = node("div", filters ? "quick-exercise-picker-body with-filters" : "quick-exercise-picker-body");
    const header = node("header", "quick-exercise-picker-heading");
    const title = node("h2", "", heading);
    title.id = "quick-exercise-picker-title";
    title.tabIndex = -1;
    const close = node("button", "button quiet", "Close");
    close.type = "button";
    close.addEventListener("click", () => dialog.close());
    const headerText = node("div");
    headerText.append(title);
    if (description) headerText.append(node("p", "hint", description));
    header.append(headerText, close);

    const label = node("label", "quick-exercise-picker-search", "Search exercises");
    const query = node("input");
    query.type = "search";
    query.autocomplete = "off";
    query.enterKeyHint = "search";
    query.autofocus = focusSearch;
    query.maxLength = 100;
    query.placeholder = "Name, muscle, or equipment";
    label.append(query);

    const status = node("p", "hint quick-exercise-picker-status");
    status.setAttribute("role", "status");
    const results = node("ul", "quick-exercise-picker-results");
    results.setAttribute("aria-label", "Matching exercises");
    body.append(header, label);
    let group, level, available, detailed, favorites;
    if (filters) {
      group = filterSelect("Equipment", "All equipment", filters.equipmentGroups);
      level = filterSelect("Difficulty", "Any difficulty", filters.difficultyLevels);
      const controls = node("div", "quick-exercise-picker-filters");
      controls.append(group.label, level.label);
      const toggles = node("div", "quick-exercise-picker-toggles");
      if (filters.availability) {
        available = filterCheckbox(`Available at ${filters.availability.name}`);
        toggles.append(available.label);
      }
      if (filters.detailedDemo) {
        detailed = filterCheckbox(filters.detailedDemo.label);
        toggles.append(detailed.label);
      }
      if (typeof filters.favorited === "function") {
        favorites = filterCheckbox("Favorites only");
        toggles.append(favorites.label);
      }
      if (toggles.childElementCount) controls.append(toggles);
      body.append(controls);
    }
    body.append(status, results);
    dialog.append(body);

    let timer;
    let request = 0;
    let selected;

    function render(exercises, text, { equipment, difficulty, availableOnly, detailedOnly, favoritesOnly }) {
      const matches = exercises.filter((exercise) => typeof exercise?.id === "string" && typeof exercise.name === "string" &&
        (!equipment || exercise.equipmentGroup === equipment) && (!difficulty || exercise.difficulty === difficulty) &&
        (!availableOnly || filters.availability.includes(exercise)) &&
        (!detailedOnly || filters.detailedDemo.includes(exercise)) &&
        (!favoritesOnly || filters.favorited(exercise)));
      for (const exercise of matches.slice(0, maximumResults)) {
        const row = node("li");
        const button = node("button", "button quick-exercise-picker-choice");
        button.type = "button";
        button.append(node("span", "quick-exercise-picker-name", exercise.name));
        const difficultyLabel = filters && Object.hasOwn(filters.difficultyLevels, exercise.difficulty)
          ? filters.difficultyLevels[exercise.difficulty] : "";
        const detail = [exercise.swapVariation, describe(exercise), difficultyLabel].filter(Boolean).join(" · ");
        if (detail) button.append(node("span", "hint", detail));
        button.addEventListener("click", () => {
          if (!dialog.open) return;
          selected = exercise;
          dialog.close();
        });
        row.append(button);
        results.append(row);
      }
      if (!matches.length && favoritesOnly) {
        status.textContent = "No favorite exercises match.";
      } else if (!matches.length && (equipment || difficulty || availableOnly || detailedOnly)) {
        status.textContent = "No exercises match these filters.";
      } else if (!matches.length) status.textContent = text ? "No exercises match your search." : "No exercises available.";
      else if (matches.length > maximumResults) {
        status.textContent = `Showing ${maximumResults} of ${matches.length} matches. Refine your search to see fewer results.`;
      } else status.textContent = `${matches.length} ${matches.length === 1 ? "exercise" : "exercises"} found.`;
    }

    async function run(text, requested, chosenFilters) {
      try {
        const matches = await search(text);
        if (requested === request && dialog.open) render(matches, text, chosenFilters);
      } catch {
        if (requested === request && dialog.open) status.textContent = "Couldn’t load exercises. Try another search.";
      } finally {
        if (requested === request && dialog.open) results.setAttribute("aria-busy", "false");
      }
    }

    function requestResults(delay = 0) {
      window.clearTimeout(timer);
      const text = query.value.trim();
      const chosenFilters = {
        equipment: group?.select.value,
        difficulty: level?.select.value,
        availableOnly: available?.input.checked,
        detailedOnly: detailed?.input.checked,
        favoritesOnly: favorites?.input.checked
      };
      const requested = ++request;
      results.replaceChildren();
      results.setAttribute("aria-busy", "true");
      if (status.textContent !== "Searching exercises…") status.textContent = "Searching exercises…";
      const load = () => run(text, requested, chosenFilters);
      if (delay) timer = window.setTimeout(load, delay);
      else load();
    }

    query.addEventListener("input", (event) => {
      if (!event.isComposing) requestResults(140);
    });
    query.addEventListener("compositionend", () => requestResults(140));
    group?.select.addEventListener("change", () => requestResults());
    level?.select.addEventListener("change", () => requestResults());
    available?.input.addEventListener("change", () => requestResults());
    detailed?.input.addEventListener("change", () => requestResults());
    favorites?.input.addEventListener("change", () => requestResults());
    query.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.isComposing) requestResults();
    });
    dialog.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !event.isComposing) {
        event.preventDefault();
        dialog.close();
      }
    });
    dialog.addEventListener("close", () => {
      window.clearTimeout(timer);
      request += 1;
      dialog.remove();
      active = undefined;
      if (opener?.isConnected) opener.focus({ preventScroll: true });
      if (selected) choose(selected);
    }, { once: true });

    document.body.append(dialog);
    active = { dialog, query };
    dialog.showModal();
    (focusSearch ? query : title).focus({ preventScroll: true });
    requestResults();
    return dialog;
  }

  window.FitnessQuickExercisePicker = { open };
})();
