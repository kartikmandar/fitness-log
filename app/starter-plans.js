"use strict";

(() => {
  const maximumRoutines = 200;
  const fullBodyDays = [["monday", "Monday"], ["thursday", "Thursday"]];
  const dayList = new Intl.ListFormat("en", { type: "conjunction" });
  const templates = {
    bodyweight: {
      label: "Bodyweight",
      equipment: "Floor space. A mat is optional.",
      workouts: [
        [
          ["oedb-1312", "Bodyweight Squat", 8],
          ["oedb-1218", "Knee Push-Up", 6],
          ["glute-bridge", "Glute bridge", 10],
          ["oedb-1215", "Reverse Snow Angel", 8],
          ["oedb-1572", "Bird Dog", 6]
        ],
        [
          ["oedb-1102", "Alternating Reverse Lunges", 6],
          ["floor-push-up", "Regular floor push-up", 6],
          ["hip-hinge", "Bodyweight hip hinge", 8],
          ["oedb-1083", "Prone Y-W-T Raises", 6],
          ["arms-down-dead-bug", "Arms-down dead bug", 6]
        ]
      ]
    },
    "minimal-equipment": {
      label: "Minimal equipment",
      equipment: "A pair of dumbbells and floor space.",
      workouts: [
        [
          ["oedb-203", "Dumbbell Goblet Squat", 8],
          ["oedb-1084", "Dumbbell Floor Press", 8],
          ["oedb-2502", "Single-Arm Dumbbell Row", 8],
          ["oedb-1652", "Dumbbell Romanian Deadlift", 8],
          ["oedb-1572", "Bird Dog", 6]
        ],
        [
          ["oedb-1366", "Dumbbell Split Squat", 6],
          ["oedb-1084", "Dumbbell Floor Press", 8],
          ["openbody-row-dumbbell-bent-over-e48eb744f6", "Bent Over Two-Dumbbell Row", 8],
          ["glute-bridge", "Glute bridge", 10],
          ["oedb-348", "Dumbbell Lateral Raise", 8]
        ]
      ]
    },
    "full-gym": {
      label: "Full gym",
      equipment: "Strength machines and a cable station.",
      workouts: [
        [
          ["oedb-371", "Leg Press", 8],
          ["oedb-129", "Chest Press", 8],
          ["oedb-1117", "Seated Cable Row", 8],
          ["oedb-2495", "Seated Leg Curl Machine", 8],
          ["oedb-1194", "Cable Pallof Press", 8]
        ],
        [
          ["oedb-369", "Leg Extension", 8],
          ["openbody-lat-pulldown-cable-e54b244975", "Lat Pulldown", 8],
          ["oedb-129", "Chest Press", 8],
          ["oedb-1143", "Machine Back Extension", 8],
          ["oedb-622", "Standing Calf Raises", 10]
        ]
      ]
    },
    "bodyweight-bands-ppl": {
      label: "Push / Pull / Legs · Bodyweight + bands",
      equipment: "Floor space and a long resistance band with a secure waist-height anchor. A mat is optional.",
      routineNames: ["Push", "Pull", "Legs"],
      days: [["monday", "Monday"], ["wednesday", "Wednesday"], ["friday", "Friday"]],
      workouts: [
        [
          ["floor-push-up", "Regular floor push-up", 8],
          ["oedb-454", "Pike Push-Up", 6],
          ["arms-down-dead-bug", "Arms-down dead bug", 6, true]
        ],
        [
          ["single-arm-band-row", "Single-arm band row", 8, true],
          ["openbody-band-pull-apart", "Band Pull-Apart", 8],
          ["oedb-1083", "Prone Y-W-T Raises", 6],
          ["short-curl-up", "Short curl-up", 8]
        ],
        [
          ["oedb-1312", "Bodyweight Squat", 10],
          ["oedb-1102", "Alternating Reverse Lunges", 6],
          ["glute-bridge", "Glute bridge", 10],
          ["double-leg-calf-raise", "Two-leg calf raise", 10],
          ["oedb-1572", "Bird Dog", 6]
        ]
      ]
    }
  };
  const sets = 2;
  const letters = ["A", "B"];

  function freeDays(template, schedule) {
    return (template.days ?? fullBodyDays)
      .map(([id, label], index) => ({ id, label, index }))
      .filter(({ id }) => !Object.hasOwn(schedule, id));
  }

  function schedulePriorities(draft, placements) {
    const { today, shift } = window.FitnessLog;
    const now = today();
    const assignedDays = new Set(placements.map(({ id }) => id));
    const { weekdays } = window.FitnessLibrary;
    const dateChanges = Object.keys(draft.dateOverrides ?? {}).some((date) => {
      const weekday = (new Date(`${date}T00:00:00Z`).getUTCDay() + 6) % 7;
      return date >= now && assignedDays.has(weekdays[weekday]);
    });
    const activation = draft.activeProgram;
    const program = activation && draft.programs?.find(({ id }) => id === activation.programId);
    return [
      dateChanges && "date changes",
      program?.weeks.length && now <= shift(activation.startDate, program.weeks.length * 7 - 1) && "the scheduled training program",
      draft.rotation?.routineIds.length && "the training rotation"
    ].filter(Boolean);
  }

  function routineName(template, index) {
    return template.routineNames?.[index] ?? `${template.label} ${letters[index]}`;
  }

  function routineCount(template) {
    return { 2: "two", 3: "three" }[template.workouts.length] ?? template.workouts.length;
  }

  function capacityMessage(template) {
    return `Free ${routineCount(template)} routine slots before adding this starter template.`;
  }

  function applyToDraft(draft, templateId, { assignDays = false, randomId }) {
    if (!Object.hasOwn(templates, templateId)) throw new Error("Choose a starter template.");
    const template = templates[templateId];
    if (draft.routines.length + template.workouts.length > maximumRoutines) {
      throw new Error(capacityMessage(template));
    }
    const names = new Set(draft.routines.map(({ name }) => name.trim().toLowerCase()));
    const added = template.workouts.map((workout, index) => {
      const base = routineName(template, index);
      let name = base;
      for (let copy = 2; names.has(name.toLowerCase()); copy += 1) name = `${base} (${copy})`;
      names.add(name.toLowerCase());
      const exercises = workout.map(([exerciseId, , reps]) => ({ exerciseId, sets, reps }));
      return { id: randomId("routine"), name, exercises };
    });
    const schedule = assignDays ? { ...draft.schedule } : draft.schedule;
    if (assignDays) {
      for (const { id, index } of freeDays(template, draft.schedule)) schedule[id] = added[index].id;
    }
    return { plan: { ...draft, routines: [...draft.routines, ...added], schedule }, firstId: added[0].id };
  }

  function element(tag, value = "", className = "") {
    const node = document.createElement(tag);
    node.textContent = value;
    node.className = className;
    return node;
  }

  function previewRoutine(template, workout, index) {
    const card = element("div", "", "starter-workout");
    card.append(element("h4", routineName(template, index)));
    const list = element("ul", "", "starter-exercises");
    list.setAttribute("role", "list");
    for (const [, name, reps, perSide] of workout) {
      const item = element("li");
      item.append(element("span", name), element("span", `${sets} × ${reps}${perSide ? " per side" : ""}`, "starter-target"));
      list.append(item);
    }
    card.append(list);
    return card;
  }

  function mount(container, { draft, edit, randomId, selectRoutine }) {
    const section = element("details", "", "starter-plans");
    section.open = draft.routines.length === 0;
    const title = element("summary", "Start from a template");
    const body = element("div", "", "starter-plans-content");
    const description = element("p", "", "hint");
    const picker = element("select");
    picker.id = "starter-template";
    for (const [id, { label }] of Object.entries(templates)) picker.add(new Option(label, id));
    const pickerField = element("div", "", "starter-equipment-label");
    const pickerLabel = element("label", "Template");
    pickerLabel.htmlFor = picker.id;
    pickerField.append(pickerLabel, picker);
    const equipment = element("p", "", "hint");
    const preview = element("div", "", "starter-workouts");
    const schedule = element("input");
    schedule.type = "checkbox";
    const scheduleLabel = element("label", "", "checkbox-label starter-schedule");
    const scheduleText = element("span");
    scheduleLabel.append(schedule, scheduleText);
    const priority = element("p", "", "hint");
    priority.id = "starter-schedule-priority";
    const add = element("button", "Add routines to draft", "button primary");
    add.type = "button";
    const status = element("p", "", "hint");
    status.hidden = true;
    status.setAttribute("role", "status");

    function updatePreview() {
      const template = templates[picker.value];
      description.textContent = `Add ${routineCount(template)} routines to the builder, adjust the targets, then save your plan.`;
      equipment.textContent = template.equipment;
      preview.replaceChildren(...template.workouts.map((workout, index) => previewRoutine(template, workout, index)));
      const placements = freeDays(template, draft.schedule);
      const names = placements.map(({ label, index }) => `${template.routineNames?.[index] ?? letters[index]} on ${label}`);
      scheduleLabel.hidden = !placements.length;
      scheduleText.textContent = placements.length ? `Add ${dayList.format(names)} to the weekly schedule` : "";
      const priorities = placements.length ? schedulePriorities(draft, placements) : [];
      priority.hidden = !priorities.length;
      priority.textContent = priorities.length ? `Workouts gives priority to ${dayList.format(priorities)} on the dates they cover.` : "";
      if (priorities.length) schedule.setAttribute("aria-describedby", priority.id);
      else schedule.removeAttribute("aria-describedby");
      schedule.checked = false;
      add.disabled = draft.routines.length + template.workouts.length > maximumRoutines;
      status.textContent = add.disabled ? capacityMessage(template) : "";
      status.hidden = !add.disabled;
    }
    picker.addEventListener("change", updatePreview);
    updatePreview();
    add.addEventListener("click", () => {
      try {
        const { plan, firstId } = applyToDraft(draft, picker.value, { assignDays: schedule.checked, randomId });
        draft.routines = plan.routines;
        draft.schedule = plan.schedule;
        selectRoutine(firstId);
        edit({ focus: "library-routine-name" });
      } catch (error) {
        status.textContent = error.message;
        status.hidden = false;
      }
    });

    body.append(description, pickerField, equipment, preview, scheduleLabel, priority, add, status);
    section.append(title, body);
    container.append(section);
  }

  window.FitnessStarters = { mount, applyToDraft };
})();
