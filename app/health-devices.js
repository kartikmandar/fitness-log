"use strict";

(function (window, document) {
  const providerLabels = new Map([
    ["healthkit", "Apple Health"],
    ["health-connect", "Health Connect"]
  ]);
  const totalEnergyMetric = "totalEnergyKcal";
  const energyCoverageFields = new Set(["coverageSeconds", "reportingDaySeconds", "totalEnergyCoverageSeconds"]);
  const measurementFields = new Map([["weightKg", "weight"], ["leanMassKg", "weight"], ["waistCm", "waist"]]);
  const endpoint = "./api/health-devices";
  const coverageEndpoint = "./api/health-coverage";
  const byId = (id) => document.getElementById(id);
  const settings = byId("settings-view");
  const pair = byId("health-device-pair");
  if (!settings || !pair) return;

  const providers = byId("health-device-provider");
  const generate = byId("health-device-generate");
  const refresh = byId("health-device-refresh");
  const list = byId("health-device-list");
  const empty = byId("health-device-empty");
  const httpsNote = byId("health-device-https-note");
  const feedback = byId("health-device-manager-status");
  const codePanel = byId("health-device-code-panel");
  const code = byId("health-device-code");
  const codeLabel = byId("health-device-code-label");
  const copy = byId("health-device-copy");
  const expires = byId("health-device-code-expiry");
  const origin = byId("health-device-origin");
  const removeDialog = byId("health-device-remove-dialog");
  const removeTitle = byId("health-device-remove-title");
  const removeSource = byId("health-device-remove-source");
  const removePreview = byId("health-device-remove-preview");
  const removeStatus = byId("health-device-remove-status");
  const removeForm = byId("health-device-remove-form");
  const removeCode = byId("health-device-remove-code");
  const removeSuffix = byId("health-device-remove-suffix");
  const removeCancel = byId("health-device-remove-cancel");
  const removeRetry = byId("health-device-remove-retry");
  const removeConfirm = byId("health-device-remove-confirm");
  const coverageOpen = byId("health-coverage-open");
  const coverageDialog = byId("health-coverage-dialog");
  const coverageSource = byId("health-coverage-source");
  const coverageHelp = byId("health-coverage-help");
  const coverageStatus = byId("health-coverage-status");
  const coverageResults = byId("health-coverage-results");
  const coverageDetail = byId("health-coverage-detail");
  const detailTitle = byId("health-coverage-detail-title");
  const detailSource = byId("health-coverage-detail-source");
  const detailBack = byId("health-coverage-back");
  const detailJump = byId("health-coverage-jump");
  const detailDate = byId("health-coverage-jump-date");
  const detailDateRange = byId("health-coverage-date-range");
  const detailNewer = byId("health-coverage-newer");
  const detailOlder = byId("health-coverage-older");
  const detailStatus = byId("health-coverage-reading-status");
  const detailRetry = byId("health-coverage-retry");
  const readingsTable = byId("health-coverage-readings");
  const readingRows = byId("health-coverage-reading-rows");
  const readingPageSize = 30;
  const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
  const deviceButtons = [];
  const locallyRevoked = new Set();
  const locallyRemoved = new Set();
  let visible = false;
  let viewVersion = 0;
  let busy = false;
  let devices;
  let expiryTimer;
  let expiresAt = 0;
  let coverageVersion = 0;
  let detail;
  let removal;

  function status(text = "", error = false) {
    feedback.textContent = text;
    feedback.classList.toggle("error", error);
  }

  function disableControls() {
    refresh.disabled = providers.disabled = generate.disabled = busy;
    for (const button of deviceButtons) button.disabled = busy;
  }

  function clearCode() {
    window.clearTimeout(expiryTimer);
    expiresAt = 0;
    code.value = "";
    expires.textContent = "";
    codePanel.hidden = true;
  }

  async function request(url, options = {}) {
    const response = await window.fetch(url, {
      credentials: "same-origin", cache: "no-store", signal: AbortSignal.timeout?.(12_000), ...options
    });
    if (!response.ok) throw new Error("Health device request failed.");
    return response.json();
  }

  function validDate(value) {
    return typeof value === "string" && Number.isFinite(Date.parse(value));
  }

  function renderDevices(data) {
    if (typeof data?.enabled !== "boolean" || !Array.isArray(data.devices) ||
        !data.devices.every((device) => device && typeof device.deviceId === "string" &&
          /^[A-Za-z0-9_-]{22}$/.test(device.deviceId) && providerLabels.has(device.provider) &&
          validDate(device.registeredAt) && (device.lastSync === null || validDate(device.lastSync)) &&
          (device.hasReadings === undefined || typeof device.hasReadings === "boolean") &&
          (device.revokedAt === null || validDate(device.revokedAt)))) {
      throw new Error("Health device response is invalid.");
    }

    devices = data;
    const canPair = data.enabled && window.location.protocol === "https:";
    pair.hidden = !canPair;
    httpsNote.hidden = canPair;
    list.hidden = !data.devices.length;
    empty.hidden = Boolean(data.devices.length);
    deviceButtons.length = 0;
    list.replaceChildren(...data.devices.map((device) => {
      const item = document.createElement("li");
      const line = document.createElement("div");
      const label = document.createElement("strong");
      const detail = document.createElement("p");
      const date = device.lastSync ? dateTime.format(new Date(device.lastSync)) : "";
      const provider = providerLabels.get(device.provider);
      const revoked = device.revokedAt !== null || locallyRevoked.has(device.deviceId);
      label.textContent = `${provider} · ${device.deviceId.slice(-6)}`;
      detail.className = "hint";
      const syncStatus = date ? `Last synced ${date}` : "Waiting for first sync";
      detail.textContent = revoked ? `Access revoked${date ? ` · ${syncStatus}` : ""}` : syncStatus;
      line.append(label, detail);
      item.append(line);
      const canRemove = removeDialog && revoked && device.hasReadings === true && !locallyRemoved.has(device.deviceId);
      if (!revoked || canRemove) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "button quiet";
        const action = canRemove ? "Remove synced readings" : "Revoke access";
        button.textContent = action;
        button.setAttribute("aria-label", `${action} for ${label.textContent}`);
        if (canRemove) button.setAttribute("aria-haspopup", "dialog");
        button.addEventListener("click", () => canRemove ? openRemoval(device, button, label.textContent)
          : revoke(device, button, label.textContent));
        deviceButtons.push(button);
        item.append(button);
      }
      return item;
    }));
    if (coverageDialog.open) updateCoverageSources();
    disableControls();
  }

  function updateCoverageSources() {
    const selected = coverageSource.value;
    const entries = devices?.devices ?? [];
    coverageSource.replaceChildren(coverageOption("", "Journal"), ...entries.map((device) => {
      const revoked = device.revokedAt !== null || locallyRevoked.has(device.deviceId);
      const label = `${providerLabels.get(device.provider)} · ${device.deviceId.slice(-6)}`;
      return coverageOption(device.deviceId, revoked ? `${label} · revoked` : label);
    }));
    coverageSource.value = entries.some(({ deviceId }) => deviceId === selected) ? selected : "";
    if (coverageSource.value !== selected) loadCoverage();
  }

  function coverageOption(value, text) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = text;
    return option;
  }

  function clearCoverage() {
    coverageVersion += 1;
    coverageHelp.textContent = "";
    coverageStatus.textContent = "";
    coverageStatus.classList.toggle("error", false);
    coverageResults.replaceChildren();
    clearDetail();
  }

  function closeCoverage() {
    clearCoverage();
    if (coverageDialog.open) coverageDialog.close();
  }

  function coverageLabel(metric) {
    if (metric === "steps") return "Steps";
    if (metric === "sleepMinutes") return "Sleep";
    const stage = window.FitnessHealthView?.sleepStages?.[metric];
    if (stage) return `Sleep stage · ${stage}`;
    const label = window.FitnessLog?.healthObservationMetrics?.[metric]?.label;
    return label ?? metric.replace(/^./, (first) => first.toUpperCase()).replace(/([a-z0-9])([A-Z])/g, "$1 $2");
  }

  function coverageRange({ firstDate, lastDate }) {
    const first = window.FitnessLog.formatDate(firstDate);
    return firstDate === lastDate ? first : `${first} to ${window.FitnessLog.formatDate(lastDate)}`;
  }

  function validCoverageRange(range) {
    return range && [range.firstDate, range.lastDate].every(validReadingDate) && range.firstDate <= range.lastDate &&
      Number.isSafeInteger(range.days) && range.days > 0;
  }

  function validReadingDate(day) {
    if (typeof day !== "string" || !/^(?!0000)\d{4}-\d{2}-\d{2}$/.test(day)) return false;
    const date = new Date(`${day}T00:00:00Z`);
    return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === day;
  }

  function coverageText(tag, text) {
    const element = document.createElement(tag);
    element.textContent = text;
    return element;
  }

  function coverageSection(period, index, currentZone, device) {
    const section = document.createElement("section");
    section.className = "health-coverage-period";
    const title = coverageText("h3", period.timezone === null ? "Journal dates" :
      period.timezone === currentZone ? `${period.timezone} · Current reporting zone` : period.timezone);
    title.id = `health-coverage-period-${index}`;
    const summary = coverageText("p",
      `${period.days.toLocaleString()} ${period.days === 1 ? "day" : "days"} with readings · ${coverageRange(period)}`);
    summary.className = "hint";

    const table = document.createElement("table");
    table.setAttribute("aria-labelledby", title.id);
    const thead = document.createElement("thead");
    const headings = document.createElement("tr");
    for (const text of ["Data type", "Days", "Date range"]) {
      const cell = coverageText("th", text);
      cell.setAttribute("scope", "col");
      headings.append(cell);
    }
    thead.append(headings);
    const body = document.createElement("tbody");
    const metrics = period.metrics.map((entry) => ({ ...entry, label: coverageLabel(entry.metric) }));
    metrics.sort((a, b) => a.label.localeCompare(b.label));
    for (const metric of metrics) {
      const row = document.createElement("tr");
      const label = document.createElement("th");
      label.setAttribute("scope", "row");
      const button = coverageText("button", metric.label);
      button.type = "button";
      button.className = "button quiet health-coverage-metric";
      button.addEventListener("click", () => openDetail(metric, period.timezone, device, button));
      label.append(button);
      row.append(label, coverageText("td", metric.days.toLocaleString()), coverageText("td", coverageRange(metric)));
      body.append(row);
    }
    table.append(thead, body);
    section.append(title, summary, table);
    return section;
  }

  function renderCoverage(data, device) {
    if (data?.source !== (device?.provider ?? "journal") || data.deviceId !== (device?.deviceId ?? null) ||
        typeof data.reportingTimezone !== "string" || !data.reportingTimezone.trim() ||
        !Array.isArray(data.periods) || !data.periods.every((period) =>
          validCoverageRange(period) && (device ? typeof period.timezone === "string" && period.timezone.trim() : period.timezone === null) &&
          Array.isArray(period.metrics) && period.metrics.length && period.metrics.every((metric) =>
            validCoverageRange(metric) && typeof metric.metric === "string" && /^[A-Za-z][A-Za-z0-9]*$/.test(metric.metric)))) {
      throw new Error("Health history response is invalid.");
    }
    const periods = data.periods.map((period) => ({
      ...period,
      metrics: period.metrics.filter(({ metric }) => !energyCoverageFields.has(metric) &&
        (metric !== totalEnergyMetric || device?.provider === "health-connect"))
    })).filter(({ metrics }) => metrics.length);
    if (!periods.length) {
      coverageStatus.textContent = "No health readings are saved for this source.";
      return;
    }
    const currentZone = data.reportingTimezone;
    periods.sort((a, b) =>
      Number(b.timezone === currentZone) - Number(a.timezone === currentZone) || b.lastDate.localeCompare(a.lastDate));
    coverageResults.replaceChildren(...periods.map((period, index) => coverageSection(period, index, currentZone, device)));
    coverageStatus.textContent = "";
  }

  function setDetailStatus(message = "", error = false) {
    detailStatus.textContent = message;
    detailStatus.classList.toggle("error", error);
  }

  function clearDetail() {
    detail = undefined;
    coverageDetail.hidden = true;
    coverageResults.hidden = false;
    coverageHelp.hidden = false;
    detailTitle.textContent = detailSource.textContent = detailDateRange.textContent = "";
    detailDate.min = detailDate.max = detailDate.value = "";
    detailNewer.textContent = "Newer readings";
    detailNewer.disabled = detailOlder.disabled = readingsTable.hidden = detailRetry.hidden = true;
    readingRows.replaceChildren();
    setDetailStatus();
  }

  function openDetail(range, timezone, device, trigger) {
    if (detail || !visible || !coverageDialog.open || !coverageResults.contains(trigger) ||
        (device?.deviceId ?? "") !== coverageSource.value) return;
    detail = { range, timezone, device, trigger, pages: [], nextBefore: null };
    coverageResults.hidden = coverageHelp.hidden = true;
    coverageDetail.hidden = false;
    detailTitle.textContent = range.label;
    const source = device ? `${providerLabels.get(device.provider)} · ${device.deviceId.slice(-6)}` : "Journal";
    detailSource.textContent = timezone === null ? source : `${source} · ${timezone}`;
    detailDate.min = range.firstDate;
    detailDate.max = detailDate.value = range.lastDate;
    detailDateRange.textContent = `Available dates · ${coverageRange(range)}`;
    detailTitle.focus();
    return loadReadings([{}]);
  }

  function backToOverview() {
    if (!detail) return;
    const { trigger } = detail;
    coverageVersion += 1;
    clearDetail();
    trigger.focus();
  }

  function readingValue(metric, value) {
    const log = window.FitnessLog;
    const measurement = measurementFields.get(metric);
    if (metric === totalEnergyMetric) return log.formatRecordedTotalEnergy(value);
    if (metric === "steps") return value.toLocaleString("en-GB", { maximumFractionDigits: 0 });
    if (metric === "sleepMinutes" || Object.hasOwn(window.FitnessHealthView?.sleepStages ?? {}, metric)) {
      const minutes = value % 60;
      if (value < 60) return `${minutes} min`;
      const hours = `${Math.floor(value / 60)} h`;
      return minutes ? `${hours} ${minutes} min` : hours;
    }
    if (measurement) {
      const unit = log.unit(measurement);
      const decimals = log.units() === "metric" ? 4 : 2;
      const amount = log.displayMeasurement(measurement, value).toLocaleString("en-GB", { maximumFractionDigits: decimals });
      return `${amount} ${unit}`;
    }
    const { unit, displayDigits = 4 } = log.healthObservationMetrics[metric] ?? {};
    const amount = value.toLocaleString("en-GB", { maximumFractionDigits: displayDigits });
    return unit ? `${amount} ${unit}` : amount;
  }

  function validateReadings(data, scope, { before, through }) {
    const { range, timezone, device } = scope;
    const log = window.FitnessLog;
    const usesTotalEnergy = range.metric === totalEnergyMetric;
    const totalEnergy = log.healthObservationMetrics[totalEnergyMetric];
    if (data?.source !== (device?.provider ?? "journal") || data.deviceId !== (device?.deviceId ?? null) ||
        data.timezone !== timezone || data.metric !== range.metric || !Array.isArray(data.readings) ||
        (usesTotalEnergy && device?.provider !== "health-connect") ||
        data.readings.length > readingPageSize || !data.readings.every((reading, index, readings) =>
          reading && validReadingDate(reading.date) && Number.isFinite(reading.value) &&
          (!usesTotalEnergy || (reading.value >= totalEnergy.min && reading.value <= totalEnergy.max &&
            log.isTotalEnergyCoverage(reading))) &&
          (!index || reading.date < readings[index - 1].date) && (!before || reading.date < before) &&
          (!through || reading.date <= through)) || (data.nextBefore !== null &&
          (data.readings.length !== readingPageSize || data.nextBefore !== data.readings.at(-1)?.date))) {
      throw new Error("Health readings response is invalid.");
    }
  }

  function renderReadings(data, pages) {
    const { readings, nextBefore } = data;
    detail.pages = pages;
    detail.nextBefore = nextBefore;
    detail.retry = undefined;
    const jumpDate = pages[0].through;
    const latestAvailable = Boolean(pages.length === 1 && jumpDate && jumpDate < detail.range.lastDate);
    detailNewer.textContent = latestAvailable ? "Latest readings" : "Newer readings";
    detailNewer.disabled = pages.length === 1 && !latestAvailable;
    detailOlder.disabled = !nextBefore;
    readingsTable.hidden = !readings.length;
    readingRows.replaceChildren(...readings.map((reading) => {
      const { date, value } = reading;
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      const time = coverageText("time", window.FitnessLog.formatDate(date));
      time.dateTime = date;
      cell.append(time);
      const amount = coverageText("td", readingValue(detail.range.metric, value));
      if (detail.range.metric === totalEnergyMetric) {
        const coverage = coverageText("div", window.FitnessLog.formatTotalEnergyCoverage(reading));
        coverage.className = "hint";
        amount.append(coverage);
      }
      row.append(cell, amount);
      return row;
    }));
    const { length } = readings;
    setDetailStatus(length ? `${length} ${length === 1 ? "reading" : "readings"} · ${coverageRange({
      firstDate: readings.at(-1).date, lastDate: readings[0].date
    })}` : "No readings are saved for this date or earlier.");
  }

  async function loadReadings(pages) {
    if (!detail || !visible || !coverageDialog.open) return;
    const scope = detail;
    const { device, range, timezone } = scope;
    const page = pages.at(-1);
    const query = new URLSearchParams({ metric: range.metric });
    if (device) {
      query.set("deviceId", device.deviceId);
      query.set("timezone", timezone);
    }
    for (const [key, value] of Object.entries(page)) query.set(key, value);
    const version = ++coverageVersion;
    const current = () => visible && coverageDialog.open && version === coverageVersion;
    if (document.activeElement === detailRetry) detailTitle.focus();
    detailRetry.hidden = true;
    setDetailStatus("Loading readings…");
    try {
      const data = await request(`${coverageEndpoint}/readings?${query}`);
      if (!current()) return;
      validateReadings(data, scope, page);
      const focused = document.activeElement;
      renderReadings(data, pages);
      if ((focused === detailNewer || focused === detailOlder) && focused.disabled) detailTitle.focus();
    } catch {
      if (!current()) return;
      detail.retry = pages;
      setDetailStatus("Could not load these health readings.", true);
      detailRetry.hidden = false;
    }
  }

  function jumpToReadingDate(event) {
    event.preventDefault();
    if (!detail) return;
    const date = detailDate.value;
    if (!validReadingDate(date) || date < detailDate.min || date > detailDate.max) return;
    return loadReadings([{ through: date }]);
  }

  function newerReadings() {
    if (!detail || detailNewer.disabled) return;
    if (detail.pages.length > 1) return loadReadings(detail.pages.slice(0, -1));
    detailDate.value = detail.range.lastDate;
    return loadReadings([{}]);
  }

  function olderReadings() {
    if (!detail?.nextBefore) return;
    return loadReadings([...detail.pages, { before: detail.nextBefore }]);
  }

  async function loadCoverage() {
    if (!visible || !coverageDialog.open) return;
    clearCoverage();
    const version = coverageVersion;
    const current = () => visible && coverageDialog.open && version === coverageVersion;
    const selected = coverageSource.value;
    const device = devices?.devices.find(({ deviceId }) => deviceId === selected);
    coverageHelp.textContent = device ? "These dates use the reporting time zone saved with each device reading." :
      "The journal includes manual and imported health entries. A device source may be unavailable for these entries.";
    coverageStatus.textContent = "Loading health history…";
    try {
      const response = await request(device ? `${coverageEndpoint}?deviceId=${encodeURIComponent(device.deviceId)}` : coverageEndpoint);
      if (current()) renderCoverage(response, device);
    } catch {
      if (!current()) return;
      coverageStatus.textContent = "Could not load health history. Close and reopen to try again.";
      coverageStatus.classList.toggle("error", true);
    }
  }

  function openCoverage() {
    if (!visible || coverageDialog.open) return;
    coverageSource.value = "";
    updateCoverageSources();
    coverageDialog.showModal();
    return loadCoverage();
  }

  async function perform(action, errorText) {
    if (busy || !visible) return;
    busy = true;
    disableControls();
    const version = viewVersion;
    const current = () => visible && viewVersion === version;
    try {
      await action(current);
    } catch {
      if (current()) status(errorText, true);
    } finally {
      busy = false;
      disableControls();
      if (visible && !current()) loadDevices();
    }
  }

  function loadDevices(manual = false, quiet = false) {
    return perform(async (current) => {
      if (!quiet) status("Checking paired devices…");
      const data = await request(endpoint);
      if (!current()) return;
      renderDevices(data);
      if (!quiet) status(manual ? "Device list refreshed." : "");
    }, quiet ? "No synced readings remain. Use Refresh devices to reload the device list."
      : "Could not load health devices. Use Refresh devices to try again.");
  }

  function createInvitation(event) {
    event.preventDefault();
    const provider = providers.value;
    if (pair.hidden || !providerLabels.has(provider)) return;
    const moveFocus = document.activeElement === generate;
    return perform(async (current) => {
      clearCode();
      status("Creating a pairing code…");
      const response = await request(endpoint, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ provider })
      });
      if (!current()) return;
      if (response?.provider !== provider || typeof response.code !== "string" ||
          !/^p1_[A-Za-z0-9_-]{32}$/.test(response.code) || !validDate(response.expiresAt)) {
        throw new Error("Pairing code response is invalid.");
      }
      expiresAt = Date.parse(response.expiresAt);
      if (expiresAt <= Date.now()) {
        clearCode();
        status("This pairing code has expired. Generate a new one.", true);
        return;
      }

      code.value = response.code;
      codeLabel.textContent = `${providerLabels.get(provider)} pairing code`;
      origin.textContent = window.location.origin;
      expires.textContent = `Expires ${dateTime.format(new Date(expiresAt))}. Each code pairs one device.`;
      codePanel.hidden = false;
      expiryTimer = window.setTimeout(() => {
        clearCode();
        status("The pairing code expired. Generate a new one.");
      }, Math.min(2_147_483_647, expiresAt - Date.now()));
      status("Pairing code ready.");
      if (moveFocus && (document.activeElement === generate || document.activeElement === document.body)) copy.focus();
    }, "Could not create a pairing code. Try again.");
  }

  async function revoke(device, button, name) {
    if (!visible || busy || !window.confirm(`Revoke access for ${name}? Previously synced readings will stay in Fitness Log.`)) return;
    const moveFocus = document.activeElement === button;
    await perform(async (current) => {
      status("Revoking access…");
      const response = await request(`${endpoint}/${device.deviceId}/revoke`, { method: "POST" });
      if (!current()) return;
      if (response?.revoked !== true) throw new Error("Device access was not confirmed revoked.");
      locallyRevoked.add(device.deviceId);
      renderDevices(devices);
      status("Device access revoked. Synced readings were kept.");
    }, "Could not revoke access. Refresh devices and try again.");
    if (moveFocus && visible && document.activeElement === document.body && !button.isConnected) refresh.focus();
  }

  function removalMessage(text = "", error = false) {
    removeStatus.textContent = text;
    removeStatus.classList.toggle("error", error);
  }

  function syncRemovalControls() {
    const ready = removal?.ready === true;
    const committing = removal?.committing === true;
    removeForm.hidden = removeConfirm.hidden = !ready;
    removeCancel.disabled = removeSuffix.disabled = committing;
    removeConfirm.disabled = !ready || committing || removeSuffix.value !== removal.suffix;
    removeRetry.hidden = removal?.retry !== true;
    removeRetry.disabled = removal?.loading === true || committing;
  }

  function closeRemoval(restoreFocus = false) {
    if (!removal) return;
    const { trigger } = removal;
    removal = undefined;
    removeSuffix.value = "";
    removeSource.textContent = removePreview.textContent = removeCode.textContent = "";
    removalMessage();
    syncRemovalControls();
    if (removeDialog.open) removeDialog.close();
    if (restoreFocus && visible) (trigger.isConnected ? trigger : refresh).focus();
  }

  function openRemoval(device, trigger, name) {
    if (!visible || busy || removal) return;
    removal = { device, trigger, suffix: device.deviceId.slice(-6), url: `${endpoint}/${device.deviceId}/remove-readings` };
    removeSource.textContent = name;
    removeCode.textContent = removal.suffix;
    removeDialog.showModal();
    removeTitle.focus();
    return loadRemovalPreview(removal);
  }

  function confirmRemoval(scope, responseConfirmed) {
    locallyRemoved.add(scope.device.deviceId);
    scope.restoreFocus = removal === scope;
    if (scope.restoreFocus) closeRemoval();
    window.dispatchEvent(new Event("fitnesslog-health-readings-removed"));
    if (devices) renderDevices(devices);
    if (coverageDialog.open) loadCoverage();
    if (visible) {
      status(responseConfirmed ? "Synced readings removed." : "No synced readings remain for this device.");
      if (!busy) return refreshAfterRemoval(scope);
    }
  }

  async function refreshAfterRemoval(scope) {
    await loadDevices(false, true);
    const active = document.activeElement;
    if (visible && !removal && scope.restoreFocus && (active === document.body || active === removeTitle ||
        !active?.isConnected || removeDialog.contains(active))) refresh.focus();
  }

  async function loadRemovalPreview(scope, checking = false) {
    if (scope.loading) return;
    scope.loading = true;
    scope.ready = false;
    scope.retry = false;
    if (removal === scope) {
      removePreview.textContent = "";
      removeSuffix.value = "";
      if (checking || document.activeElement === removeRetry) removeTitle.focus();
      removalMessage(checking ? "Checking whether the readings were removed…" : "Checking saved readings…");
      syncRemovalControls();
    }
    try {
      const data = await request(scope.url);
      const { dates, firstDate, lastDate, metrics, hasReadings } = data ?? {};
      if (data?.deviceId !== scope.device.deviceId || data.provider !== scope.device.provider ||
          typeof hasReadings !== "boolean" || !Number.isSafeInteger(dates) || dates < 0 ||
          !Number.isSafeInteger(metrics) || metrics < 0 || Boolean(dates) !== Boolean(metrics) ||
          (dates ? (!hasReadings || !validCoverageRange({ days: dates, firstDate, lastDate }))
            : firstDate !== null || lastDate !== null)) {
        throw new Error("Health removal preview is invalid.");
      }
      if (removal !== scope && !checking) return;
      if (!hasReadings) return confirmRemoval(scope, false);
      if (removal !== scope) return;
      const dayCount = `${dates.toLocaleString()} reporting ${dates === 1 ? "date" : "dates"}`;
      const metricCount = `${metrics.toLocaleString()} measurement ${metrics === 1 ? "type" : "types"}`;
      removePreview.textContent = dates ? `${dayCount} · ${metricCount} · ${coverageRange({ firstDate, lastDate })}`
        : "0 reporting dates · 0 measurement types. Saved correction records are present.";
      scope.ready = true;
      removalMessage(checking ? "Readings are still saved. Review the current counts and type the suffix to try again." : "");
    } catch {
      if (removal !== scope) return;
      scope.retry = true;
      removalMessage(checking ? "Could not confirm removal. Check the saved readings before trying again."
        : "Could not check the saved readings. Try again.", true);
    } finally {
      scope.loading = false;
      if (removal === scope) syncRemovalControls();
    }
  }

  async function removeReadings(event) {
    event.preventDefault();
    const scope = removal;
    if (!scope?.ready || scope.committing || busy || removeSuffix.value !== scope.suffix) return;
    scope.committing = true;
    removalMessage("Removing synced readings…");
    syncRemovalControls();
    try {
      await perform(async () => {
        try {
          const result = await request(scope.url, { method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ deviceSuffix: scope.suffix }) });
          if (result?.removed !== true || !Number.isSafeInteger(result.revision) || result.revision < 0) {
            throw new Error("Removal was not confirmed.");
          }
        } catch {
          await loadRemovalPreview(scope, true);
          return;
        }
        confirmRemoval(scope, true);
      }, "Could not confirm removal. Check the saved readings before trying again.");
    } finally {
      scope.committing = false;
      if (removal === scope) syncRemovalControls();
      if (visible && locallyRemoved.has(scope.device.deviceId)) await refreshAfterRemoval(scope);
    }
  }

  async function copyInvitation() {
    if (!visible || codePanel.hidden) return;
    if (expiresAt <= Date.now()) {
      clearCode();
      status("The pairing code expired. Generate a new one.");
      return;
    }
    const value = code.value;
    try {
      await window.navigator.clipboard.writeText(value);
      if (code.value === value) status("Pairing code copied.");
    } catch {
      if (code.value !== value) return;
      code.focus();
      code.select();
      status("Pairing code selected. Use your browser’s copy command.");
    }
  }

  function syncVisibility() {
    if (visible === !settings.hidden) return;
    visible = !settings.hidden;
    viewVersion += 1;
    if (visible) loadDevices();
    else {
      clearCode();
      closeCoverage();
      closeRemoval();
      status();
    }
  }

  pair.addEventListener("submit", createInvitation);
  refresh.addEventListener("click", () => loadDevices(true));
  copy.addEventListener("click", copyInvitation);
  removeForm?.addEventListener("submit", removeReadings);
  removeSuffix?.addEventListener("input", syncRemovalControls);
  removeCancel?.addEventListener("click", () => {
    if (!removal?.committing) closeRemoval(true);
  });
  removeRetry?.addEventListener("click", () => {
    if (removal) loadRemovalPreview(removal);
  });
  removeDialog?.addEventListener("cancel", (event) => {
    event.preventDefault();
    if (!removal?.committing) closeRemoval(true);
  });
  coverageOpen.addEventListener("click", openCoverage);
  coverageSource.addEventListener("change", loadCoverage);
  detailBack.addEventListener("click", backToOverview);
  detailJump.addEventListener("submit", jumpToReadingDate);
  detailNewer.addEventListener("click", newerReadings);
  detailOlder.addEventListener("click", olderReadings);
  detailRetry.addEventListener("click", () => detail?.retry && loadReadings(detail.retry));
  coverageDialog.addEventListener("close", () => {
    if (coverageDialog.open) return;
    clearCoverage();
    if (visible) coverageOpen.focus();
  });
  window.addEventListener("pagehide", () => {
    visible = false;
    viewVersion += 1;
    clearCode();
    closeCoverage();
    closeRemoval();
  });
  window.addEventListener("pageshow", syncVisibility);
  new window.MutationObserver(syncVisibility).observe(settings, { attributeFilter: ["hidden"] });
  syncVisibility();
})(window, document);
