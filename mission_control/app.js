"use strict";

const sections = [
  ["overview", "Overview", "◉"],
  ["mission", "Mission", "▤"],
  ["crew", "Navigation & Resources", "⌖"],
  ["messages", "Communications", "⇄"],
  ["incidents", "Incidents", "⚠"],
  ["settings", "System & Training", "⚙"]
];
const sectionAliases = {
  planning: "mission",
  monitoring: "crew",
  communications: "messages",
  admin: "settings"
};

const $ = (selector, node = document) => node.querySelector(selector);
const escape = value => String(value ?? "").replace(/[&<>"']/g, char => (
  {"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[char]
));
const view = $("#view");
let identity, tab, epoch = 0, timer, draft, control, deployedId = "";
const bytes = count => count == null ? "Unavailable" :
  count >= 1024 ** 3 ? `${(count / 1024 ** 3).toFixed(2)} GiB` : `${(count / 1024 ** 2).toFixed(1)} MiB`;
const num = decimal => decimal == null ? "Unavailable" : Number(decimal).toLocaleString(undefined, {maximumFractionDigits: 3});
const date = unix => !Number.isFinite(unix) || unix < 1577836800 || unix > Date.now() / 1000 + 86400
  ? "Time unavailable" : new Date(unix * 1000).toLocaleString();
const statusPill = (value, tone = "") => {
  const cls = tone || String(value || "").toLowerCase().replace(/[^a-z0-9]+/g, "-");
  return `<span class="status ${escape(cls)}">${escape(value)}</span>`;
};
const heading = (title, text = "") => `<div class="heading"><h1>${escape(title)}</h1>${text ? `<p>${escape(text)}</p>` : ""}</div>`;
const panel = (title, html, extraClass = "") => `<section class="panel ${extraClass}"><h2>${escape(title)}</h2>${html}</section>`;
const action = (label, id, css = "") => `<button type="button" id="${id}" class="${css}">${escape(label)}</button>`;
const options = (values, selected) => values.map(value =>
  `<option value="${escape(value[0])}" ${String(selected) === String(value[0]) ? "selected" : ""}>${escape(value[1])}</option>`).join("");
const field = (name, label, attrs = "") => `<label>${escape(label)}<input name="${name}" ${attrs}></label>`;
const formData = form => Object.fromEntries(new FormData(form));

function online(isOnline) {
  $("#connection").textContent = isOnline ? "UNO Q Connected" : "UNO Q Offline";
  $("#connection").classList.toggle("offline", !isOnline);
}
function notice(text = "", failure = false) {
  const element = $("#notice");
  element.hidden = !text;
  element.textContent = text;
  element.classList.toggle("error", failure);
}
async function api(path, {method = "GET", body, raw} = {}) {
  let response;
  const headers = {"X-EXO-Request": "1"};
  try {
    if (body !== undefined) headers["Content-Type"] = "application/json";
    response = await fetch(path, {method, headers, body: raw ?? (body === undefined ? undefined : JSON.stringify(body))});
    online(true);
  } catch (error) {
    online(false);
    throw error;
  }
  const result = await response.json();
  if (response.status === 401 && !path.endsWith("/pair")) {
    identity = null;
    showPair();
  }
  if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "Request could not be completed.");
  return result;
}
function handler(selector, run, event = "click") {
  $(selector)?.addEventListener(event, async e => {
    e.preventDefault();
    try { notice(); await run(e); } catch (error) { notice(error.message, true); }
  });
}
function display(html, instance = epoch) {
  if (instance !== epoch) return false;
  view.innerHTML = html;
  return true;
}
function refresh(run, ms, instance = epoch) {
  clearInterval(timer);
  timer = setInterval(async () => {
    if (instance !== epoch || document.hidden) return;
    try { await run(); } catch (error) { notice(error.message, true); }
  }, ms);
}
function download(name, value) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], {type: "application/json"}));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function showPair() {
  identity = null;
  if (typeof stopAtlas === "function") stopAtlas();
  clearInterval(timer);
  epoch++;
  $("#identity").textContent = "Browser unpaired";
  display(`<section class="panel pair"><p class="kicker">Ground Mission Control</p><h1>Pair this browser</h1>
    <p class="muted">Enter the 8-digit pairing code from the UNO Q terminal (<code>exo_pair_cli.py</code>) or handheld connectivity menu.</p>
    <form id="pair-form">${field("code", "Authorization code", 'required inputmode="numeric" pattern="[0-9]{8}" maxlength="8" autocomplete="one-time-code"')}
    <label>Role<select name="endpoint"><option value="control">Mission Control (Ground)</option><option value="crew">Crew Observer</option></select></label>
    <button class="primary">Authorize Browser</button></form></section>`);
  handler("#pair-form", async e => {
    identity = await api("/api/pair", {method: "POST", body: formData(e.target)});
    await route();
  }, "submit");
}

let heartbeatBusy = false;
async function heartbeat() {
  if (heartbeatBusy || identity?.channel !== "control") return;
  heartbeatBusy = true;
  try {
    await api("/api/echo/contact", {method:"POST",body:{}});
  } catch (error) {
    online(false);
  } finally {
    heartbeatBusy = false;
  }
}
setInterval(heartbeat, 5000);

async function route() {
  if (typeof stopAtlas === "function") stopAtlas();
  if (!identity) return showPair();
  clearInterval(timer);
  const instance = ++epoch;
  await heartbeat();
  if (instance !== epoch) return;
  const rawTab = location.hash.slice(1);
  tab = sectionAliases[rawTab] || rawTab;
  if (!sections.some(item => item[0] === tab)) tab = "overview";
  control = Boolean(identity.can_manage);
  $("#mobile-nav").value = tab;
  $("#identity").textContent = `${identity.name} · ${identity.channel === "control" ? "Ground Control" : "Crew Observer"}`;
  document.querySelectorAll("nav a").forEach(link => link.toggleAttribute("aria-current", link.hash === `#${tab}`));
  $(`nav a[href="#${tab}"]`)?.setAttribute("aria-current", "page");
  notice();
  display(heading(sections.find(item => item[0] === tab)[1], "Loading from UNO Q…"), instance);
  try {
    const render = {overview, mission, crew, messages, incidents, settings}[tab];
    await render(instance);
  } catch (error) {
    if (instance === epoch) notice(error.message, true);
  }
}

const readableEventKind = kind => ({
  FAULT_DETECTED: "Anomaly Detected",
  ANOMALY_CORRELATED: "Related Issue Detected",
  OPERATOR_VERIFIED: "Crew Verified Incident",
  PROCEDURE_SELECTED: "Procedure Selected",
  CHECKLIST_STEP: "Checklist Step Confirmed",
  REPORT_PREPARED: "Incident Report Prepared",
  REPORT_QUEUED: "Report Queued for Delivery",
  RECEIVER_ACKNOWLEDGED: "Ground Control Acknowledged Receipt",
  INCIDENT_RESOLVED: "Incident Resolved",
}[kind] || kind);

function cleanTimeline(entries, includeIds = false) {
  if (!entries?.length) return '<p class="muted">No recorded activity yet.</p>';
  return `<ol class="list">${entries.map(e => `<li><time>${includeIds ? `#${escape(e.id)} · ` : ""}${escape(date(e.at))}</time>
    <div><strong>${escape(e.category || readableEventKind(e.kind))}${e.is_simulated ? " [Simulated]" : ""}</strong> · ${escape(e.detail)}</div></li>`).join("")}</ol>`;
}

// 1. OVERVIEW
async function overview(instance) {
  const state = await api("/api/overview");
  const {mission: m, navigation: nav, resources: res, aegis, echo: echoSt, crew_telemetry: crewTel, blackout_frozen: frozen} = state;
  const hasMission = Boolean(m?.mission_id && m.title !== "No active mission");
  const p = m?.progress || {percent: 0, completed_tasks: 0, applicable_tasks: 0};
  const commOnline = !frozen && echoSt?.state && !/offline|unavailable|blackout/i.test(echoSt.state) && !(echoSt.outage && !echoSt.outage.restored);
  const resText = res?.hours == null ? "Unavailable" : `${num(res.hours)} h left (${res.limiting})`;
  const resTone = Object.values(res?.readings || {}).some(r => r.status === "Critical") ? "critical"
    : Object.values(res?.readings || {}).some(r => r.status === "Warning") ? "warning" : "ok";

  const missionHero = hasMission ? `
    <section class="panel hero">
      <p class="kicker">Active Mission · ${p.percent}% Complete</p>
      <h2>${escape(m.title)}</h2>
      <progress value="${p.percent}" max="100" aria-label="Mission progress"></progress>
      <p>${p.completed_tasks} of ${p.applicable_tasks} objectives complete · <a href="#mission">Manage Mission</a></p>
    </section>` : `
    <section class="panel hero">
      <p class="kicker">No Active Mission</p>
      <h2>Ready for Mission Upload</h2>
      <p class="muted">Upload a PDF or UTF-8 TXT mission brief to index it on the UNO Q and deploy it to the crew handheld.</p>
      <div class="actions"><a href="#mission" class="button primary">Upload Mission</a></div>
    </section>`;

  const freezeBanner = frozen ? `
    <section class="panel banner-warn">
      <p>${statusPill("Communication Blackout", "elevated")}</p>
      <p>Showing last telemetry received at ${escape(date(state.frozen_at))}. Crew actions taken during the outage will sync when communication is restored.</p>
    </section>` : "";

  if (!display(`${heading("Overview", "Ground Mission Control · Live operational summary")}
    ${freezeBanner}
    ${missionHero}
    <div class="grid stack">
      ${panel("UNO Q & Crew", `<p class="metric">${statusPill("UNO Q Connected", "ok")}</p>
        <p>${escape(crewTel?.handheld_connected ? "Crew handheld active" : "Waiting for crew update")}</p>
        <p class="small muted">Last telemetry: ${escape(date(crewTel?.last_telemetry_at))}</p>`)}
      ${panel("Communications", `<p class="metric">${commOnline ? statusPill("Available", "ok") : statusPill(frozen ? "Blackout" : "Offline", "warning")}</p>
        <p class="muted">${escape(commOnline ? "ECHO link ready" : "Messages queue until link returns")}</p>`)}
      ${panel("Resource Health", `<p class="metric">${statusPill(resText, resTone)}</p>
        <p class="muted">${Object.values(res?.readings || {}).some(r => r.source === "Simulated") ? "Includes simulated readings" : "Manual / configured limits"}</p>`)}
      ${panel("Active Emergencies", `<p class="metric">${aegis?.incident_id ? statusPill(`${aegis.severity}: ${aegis.title || "Active Incident"}`, "critical") : statusPill("All Systems Normal", "ok")}</p>
        <p class="muted">${aegis?.incident_id ? `${escape(aegis.state)} · Crew checklist ${aegis.checklist_done || 0}/${aegis.checklist_total || 0}` : "No active emergencies"}</p>
        ${aegis?.incident_id ? '<p><a href="#incidents">Open Incidents</a></p>' : ""}`)}
    </div>
    ${panel("Recent Important Activity", cleanTimeline((state.events || []).slice(0, 5), false))}`, instance)) return;
}

// 2. MISSION (3-Stage Upload -> Review -> Deploy)
function newDraft() {
  return {
    mission: {
      schema_version: "exo-mission-v2",
      mission_id: "",
      title: "",
      description: "",
      objectives: [],
      phases: [],
      tasks: [],
      contingency_procedures: [],
      waypoints: [],
      resource_config: {},
      version: "1.0.0",
      revision: 1,
      safety_notice: "Verify extracted details before deploying."
    },
    documents: []
  };
}

function deriveMissionId(name) {
  const stem = String(name || "MISSION").replace(/\.[^.]+$/, "").toUpperCase().replace(/[^A-Z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  return (stem || "MISSION").slice(0, 24);
}

const collections = [
  ["phases", "Phases", "phase_id", [["phase_id", "Phase ID"], ["title", "Title"], ["description", "Description", "text"]]],
  ["tasks", "Tasks", "task_id", [["task_id", "Task ID"], ["title", "Title"], ["phase_id", "Phase ID"], ["instructions", "Instructions", "text"],
    ["doc_refs", "Source document IDs", "lines"]]],
  ["contingency_procedures", "Emergency Procedures", "contingency_id",
    [["contingency_id", "Procedure ID"], ["title", "Title"], ["trigger_condition", "Trigger", "text"], ["steps", "Steps (one per line)", "lines"]]],
  ["waypoints", "Waypoints", "waypoint_id", [["waypoint_id", "Waypoint ID"], ["name", "Name"], ["lunar_lat", "Latitude", "number"], ["lunar_lon", "Longitude", "number"]]]
];

function bound(path, label, value, kind = "string") {
  const text = kind === "lines" ? (value || []).join("\n") : kind === "json" ? JSON.stringify(value ?? null, null, 2) : value ?? "";
  const attrs = `data-path="${escape(path)}" data-kind="${kind}"`;
  return `<label>${escape(label)}${["text", "lines", "json"].includes(kind) ? `<textarea ${attrs}>${escape(text)}</textarea>` :
    `<input ${attrs} value="${escape(text)}" ${kind === "number" ? 'type="number" step="any"' : ''}>`}</label>`;
}
function fromPath(object, path) {
  const keys = path.split(".");
  const leaf = keys.pop();
  return [keys.reduce((item, k) => item[k], object), leaf];
}

async function mission(instance, selected = null) {
  if (!control) {
    display(heading("Mission", "Ground Management access is required to upload or deploy missions."), instance);
    return;
  }
  const [catalog, ov] = await Promise.all([api("/api/missions"), api("/api/overview")]);
  if (instance !== epoch) return;
  const activeMission = ov.mission;
  const hasActive = Boolean(activeMission?.mission_id && activeMission.title !== "No active mission");
  if (!draft || selected !== null) {
    const id = selected === "" ? "" : (selected ?? (hasActive ? activeMission.mission_id : ""));
    const loaded = id ? await api(`/api/missions/${encodeURIComponent(id)}`) : null;
    if (instance !== epoch) return;
    draft = {
      bundle: loaded?.bundle ?? newDraft(),
      checksum: loaded?.checksum ?? null,
      id: id || "",
      approved: false,
      review: null,
      dirty: false
    };
  }
  renderMission(instance, catalog, activeMission, hasActive);
}

function renderMission(instance, catalog, activeMission, hasActive) {
  const {bundle} = draft;
  const m = bundle.mission;
  const config = m.resource_config ?? {};
  const hasDocs = (bundle.documents || []).length > 0;
  const hasReview = Boolean(draft.review && !draft.dirty);
  const isDeployed = hasActive && (deployedId === activeMission.mission_id || (!draft.dirty && m.mission_id === activeMission.mission_id));

  const deployedBanner = hasActive ? `
    <section class="panel banner-ok">
      <div class="actions" style="justify-content:space-between">
        <div>
          <p>${statusPill("Mission Deployed", "ok")}</p>
          <h2>${escape(activeMission.title)}</h2>
          <p class="small muted">Active and indexed locally on UNO Q for offline handheld Mission AI.</p>
        </div>
        <div class="actions">
          ${action("Replace Mission", "replace-mission")}
          ${action("Unload Mission", "unload-mission", "danger")}
        </div>
      </div>
    </section>` : "";

  const stepper = `
    <div class="stepper">
      <div class="step-card ${hasDocs ? "done" : "active"}"><small>Step 1</small><strong>Upload PDF or TXT</strong></div>
      <div class="step-card ${hasReview ? "done" : hasDocs ? "active" : ""}"><small>Step 2</small><strong>Review & Validate</strong></div>
      <div class="step-card ${isDeployed ? "done" : hasReview ? "active" : ""}"><small>Step 3</small><strong>Deploy to Handheld</strong></div>
    </div>`;

  const docList = (bundle.documents || []).map((doc, i) => `
    <li>
      <div class="actions" style="justify-content:space-between">
        <strong>${escape(doc.title || "Uploaded Document")}</strong>
        <span class="small muted">${doc.sections?.length || 0} sections</span>
      </div>
      <details>
        <summary>View Document</summary>
        <div class="doc-preview">${(doc.sections || []).map(s => `<p><strong>${escape(s.heading || "Section")}</strong><br>${escape(s.body || "")}</p>`).join("") || '<p class="muted">No extracted text.</p>'}</div>
      </details>
      <div class="actions"><button type="button" class="danger" data-remove="documents:${i}">Remove Document</button></div>
    </li>`).join("");

  if (!display(`${heading("Mission Deployment", "Upload a mission document, review extracted details, and deploy to the crew handheld.")}
    ${deployedBanner}
    ${stepper}
    <div class="stack">
      ${panel("1. Upload Mission Document (PDF or UTF-8 TXT)", `
        <p class="muted">Files selected on your laptop are uploaded directly to the UNO Q server and indexed locally for offline Mission AI.</p>
        <label>Import mission package (.json)<input id="import-mission" type="file" accept=".json,application/json"></label>
        <p><strong>${escape(m.mission_id)} · Rev ${escape(m.revision ?? 1)} · ${bundle.documents?.length ?? 0} documents</strong></p>
        <p class="muted">${bundle.training_signature ? "Signed training only. Changes invalidate the signature." : "Document uploads are unverified references. Do not use as emergency procedures."}</p>
        <label>Add reference (PDF, TXT, Markdown)<input type="file" id="document-upload" accept=".pdf,.txt,.md"></label>
        ${hasDocs ? `<ul class="list">${docList}</ul>` : '<p class="small muted">No mission documents uploaded yet.</p>'}
        ${catalog.length ? `<details><summary>Load Previously Saved Mission (${catalog.length})</summary>
          <div class="actions"><select id="mission-select">${options([["", "Create new mission"], ...catalog.map(x => [x.id, x.title])], draft.id || "")}</select></div>
        </details>` : ""}`)}

      ${panel("2. Review Extracted Information & Configuration", `
        <div class="fields">
          ${bound("mission.title", "Mission Name", m.title)}
          ${bound("mission.mission_id", "Mission Code (Uppercase, e.g. LUNA-02)", m.mission_id)}
        </div>
        ${bound("mission.description", "Mission Summary", m.description, "text")}
        <details><summary>Advanced Configuration (Objectives, Tasks, Waypoints, Resources, JSON)</summary>
          <div class="stack">
            ${bound("mission.objectives", "Objectives (one per line)", m.objectives, "lines")}
            ${collections.map(([key, title, id, fields]) => `<div><h3>${escape(title)}</h3>
              ${(m[key] || []).map((entry, i) => `<details><summary>${escape(entry.title || entry.name || entry[id] || "Item")}</summary><div class="stack">
              ${fields.map(([k, label, kind]) => bound(`mission.${key}.${i}.${k}`, label, entry[k], kind)).join("")}
              <button type="button" class="danger" data-remove="${key}:${i}">Remove</button></div></details>`).join("")}
              <button type="button" data-add="${key}">Add ${escape(key === "contingency_procedures" ? "procedure" : key.slice(0, -1))}</button></div>`).join("")}
            <div><h3>Resource Limits</h3>
              ${Object.entries({oxygen: "L", water: "L", power: "Wh"}).map(([key, unit]) => `
                <details><summary>${key.toUpperCase()} (${unit})</summary><div>${config[key] ? `<div class="fields">
                  ${["capacity", "rate", "warning", "critical"].map(k => bound(`mission.resource_config.${key}.${k}`, k === "rate" ? `Rate (${unit}/h)` : k, config[key][k], "number")).join("")}
                  </div><button type="button" class="danger" data-config="${key}">Remove</button>` : `<button type="button" data-config="${key}">Configure ${key}</button>`}</div></details>`).join("")}
            </div>
            <div class="actions">
              ${action("Export JSON", "export-mission")}

            </div>
          </div>
        </details>
        <div class="actions">
          ${action("Save & Validate Mission", "validate-mission", "primary")}
        </div>`)}

      ${panel("3. Deploy to Handheld", hasReview ? `
        <p>${statusPill("Validated on UNO Q", "ok")} Ready to deploy <strong>${escape(draft.review.mission.title)}</strong> (${draft.review.documents.length} document${draft.review.documents.length === 1 ? "" : "s"}).</p>
        <label class="check"><input id="review-confirm" type="checkbox">I have reviewed the mission details and extracted document sections.</label>
        <div class="actions">${action("Deploy to Handheld", "activate-draft", "primary")}</div>
      ` : `<p class="muted">Complete Step 1 and click <strong>Save & Validate Mission</strong> in Step 2 before deploying.</p>`)}
    </div>`, instance)) return;

  const markDirty = () => {
    draft.dirty = true;
    draft.review = null;
    $("#activate-draft")?.setAttribute("disabled", "");
  };

  view.querySelectorAll("[data-path]").forEach(input => input.addEventListener("change", () => {
    try {
      const [object, key] = fromPath(bundle, input.dataset.path);
      const value = input.value.trim();
      if (!value) {
        if (input.dataset.kind === "lines") object[key] = [];
        else delete object[key];
      } else {
        const convert = {
          number: () => Number(value),
          lines: () => value.split("\n").map(x => x.trim()).filter(Boolean),
          json: () => JSON.parse(value)
        }[input.dataset.kind];
        object[key] = convert ? convert() : value;
      }
      input.setCustomValidity("");
      markDirty();
    } catch {
      input.setCustomValidity("Invalid format");
      input.reportValidity();
    }
  }));

  handler("#replace-mission", async () => {
    draft = {bundle: newDraft(), checksum: null, id: "", approved: false, review: null, dirty: false};
    deployedId = "";
    renderMission(instance, catalog, activeMission, hasActive);
    notice("Ready to upload a replacement mission.");
  });
  handler("#unload-mission", async () => {
    await api("/api/missions/clear", {method: "POST", body: {}});
    deployedId = "";
    draft = null;
    await mission(instance, "");
    notice("Mission unloaded. Handheld now shows No active mission.");
  });
  handler("#mission-select", async e => {
    await mission(instance, e.target.value);
  }, "change");
  handler("#document-upload", async e => {
    const file = e.target.files[0];
    if (!file) return;
    if (file.size > 4 * 1024 ** 2) throw new Error("Document exceeds 4 MiB.");
    notice("Uploading and extracting document on UNO Q…");
    const doc = await api(`/api/documents/extract?filename=${encodeURIComponent(file.name)}`, {method: "POST", raw: file});
    bundle.documents.push(doc);
    if (!m.title) m.title = doc.title || file.name.replace(/\.[^.]+$/, "");
    if (!m.mission_id) m.mission_id = deriveMissionId(file.name);
    if (!m.description) m.description = `Mission brief extracted from ${file.name} (${doc.sections?.length || 0} sections).`;
    markDirty();
    renderMission(instance, catalog, activeMission, hasActive);
    notice(`Extracted ${doc.sections?.length || 0} sections from ${file.name}.`);
  }, "change");
  handler("#export-mission", () => download(`${m.mission_id || "exo-mission"}.json`, bundle));
  handler("#import-mission", async e => {
    const file = e.target.files[0];
    if (!file) return;
    if (file.size > 2*1024**2 || !/\.json$/i.test(file.name)) throw new Error("Choose a JSON mission under 2 MiB.");
    notice("Checking mission structure and signature…");
    let imported;
    try { imported = JSON.parse(await file.text()); }
    catch { throw new Error("Invalid JSON. Select the original mission package."); }
    await api("/api/missions/validate", {method: "POST", body: {bundle: imported}});
    imported.documents ??= [];
    notice("Import validated. Review the document, save, then activate.");
    draft = {bundle: imported, checksum: null, id: "", review: null, dirty: true};
    renderMission(instance, catalog, activeMission, hasActive);
  }, "change");

  view.querySelectorAll("[data-add]").forEach(btn => btn.onclick = () => {
    (m[btn.dataset.add] ??= []).push({});
    markDirty();
    renderMission(instance, catalog, activeMission, hasActive);
  });
  view.querySelectorAll("[data-remove]").forEach(btn => btn.onclick = () => {
    const [key, i] = btn.dataset.remove.split(":");
    (key === "documents" ? bundle.documents : m[key]).splice(Number(i), 1);
    markDirty();
    renderMission(instance, catalog, activeMission, hasActive);
  });
  view.querySelectorAll("[data-config]").forEach(btn => btn.onclick = () => {
    const key = btn.dataset.config;
    m.resource_config = config;
    if (config[key]) delete config[key];
    else config[key] = {capacity: null, rate: null, warning: 25, critical: 10};
    markDirty();
    renderMission(instance, catalog, activeMission, hasActive);
  });

  handler("#validate-mission", async () => {
    if (view.querySelector(":invalid")) throw new Error("Correct invalid fields before saving.");
    if (!m.mission_id) m.mission_id = deriveMissionId(m.title || "MISSION");
    if (!m.title) m.title = m.mission_id;
    const expected = draft.id === m.mission_id ? draft.checksum : null;
    const saved = await api("/api/missions", {method: "POST", body: {bundle, expected}});
    draft.checksum = saved.checksum;
    draft.id = m.mission_id;
    draft.dirty = false;
    draft.review = await api("/api/missions/validate", {method: "POST", body: {bundle}});
    renderMission(instance, catalog, activeMission, hasActive);
    notice("Mission saved and validated on UNO Q. Confirm Step 3 to deploy.");
  });

  handler("#activate-draft", async () => {
    if (!$("#review-confirm")?.checked) throw new Error("Confirm that you reviewed the mission details.");
    await api(`/api/missions/${encodeURIComponent(m.mission_id)}/activate`, {
      method: "POST",
      body: {checksum: draft.review.checksum, reviewed: true, approved: false}
    });
    deployedId = m.mission_id;
    await mission(instance, m.mission_id);
    notice(`Mission Deployed: ${m.title} is now active and indexed on the handheld.`);
  });
}

// 3. CREW (Read-Only Observational Telemetry)
async function crew(instance) {
  async function reload() {
    const [ov, res] = await Promise.all([api("/api/overview"), api("/api/resources")]);
    if (instance !== epoch) return;
    const nav = ov.navigation || {};
    const integ = nav.integrity || {};
    const crewTel = ov.crew_telemetry || {};
    const frozen = Boolean(ov.blackout_frozen);
    const pos = nav.position || integ.last_reliable;
    const posTag = frozen ? statusPill("Frozen (Blackout)", "warning")
      : integ.is_simulated ? statusPill("Simulated", "warning")
      : integ.state === "VALID" ? statusPill("Reliable", "ok")
      : integ.state ? statusPill(integ.state, "warning") : statusPill("Unavailable", "muted");
    const posText = pos ? `${Number(pos.lat).toFixed(5)}, ${Number(pos.lon).toFixed(5)} (${pos.body || "Earth"})` : "Unavailable";
    const readings = ov.resources?.readings || res.readings || {};

    $("#crew-body").innerHTML = `
      ${frozen ? `<section class="panel banner-warn"><p>${statusPill("Communication Blackout", "elevated")}</p>
        <p>Telemetry frozen at ${escape(date(ov.frozen_at))}. Updates resume automatically when communication returns.</p></section>` : ""}
      <div class="grid stack">
        ${panel("Device Connection", `<p class="metric">${frozen ? "Blackout (Frozen)" : (crewTel.handheld_connected ? "Connected" : "Waiting")}</p>
          <p class="muted">Last telemetry: ${escape(date(crewTel.last_telemetry_at))}</p>
          <p class="small muted">Age: ${integ.age_sec != null ? `${num(integ.age_sec)}s` : "Unavailable"}</p>`)}
        ${panel("Reliable Location", `<p>${posTag}</p><p class="metric">${escape(posText)}</p>
          <p class="small muted">${escape(integ.reason || "No position fix")}</p>`)}
        ${panel("Heading", `<p class="metric">${crewTel.heading_deg != null ? `${num(crewTel.heading_deg)}°` : "Unavailable"}</p>
          <p class="muted">${escape(crewTel.heading_reference || "Compass")}</p>`)}
        ${panel("Mission Progress", `<p class="metric">${ov.mission?.progress?.percent ?? 0}%</p>
          <p class="muted">${ov.mission?.progress?.completed_tasks ?? 0} of ${ov.mission?.progress?.applicable_tasks ?? 0} objectives · ${escape(ov.mission?.current_task?.title || "No active task")}</p>`)}
      </div>
      ${panel("Resources & Estimated Endurance", `
        <p><strong>Overall Endurance:</strong> ${res.hours == null ? "Unavailable" : `${num(res.hours)} h (${escape(res.limiting)})`}</p>
        <div class="grid">${Object.entries(readings).map(([k, r]) => `
          <div>
            <strong>${escape(k.toUpperCase())}</strong> ${statusPill(r.source || "Unrecorded", r.source === "Simulated" ? "warning" : "")}<br>
            ${r.quantity == null ? "Unavailable" : `${num(r.quantity)} / ${num(r.capacity)} ${escape(r.unit)} (${num(r.percent)}%)`}<br>
            <span class="small muted">${escape(r.status)}${r.hours != null ? ` · ~${num(r.hours)} h left` : ""}</span>
          </div>`).join("")}</div>`)}`;
  }
  if (!display(`${heading("Crew Monitoring", "Read-only observational telemetry. Crew controls remain on the handheld.")}<div id="crew-body" class="stack"></div>`, instance)) return;
  await reload();
  refresh(reload, 4000, instance);
}

// 4. MESSAGES (Conversation, Queued, Emergency Reports)
function stableId() {
  const values = crypto.getRandomValues(new Uint8Array(16));
  return [...values].map(n => n.toString(16).padStart(2, "0")).join("");
}

async function messages(instance) {
  const key = `exo-outbox-${identity.id}`, channel = identity.channel, id = identity.id;
  const outbox = () => JSON.parse(localStorage.getItem(key) || "[]");
  let syncing = false, filterView = "all";

  async function sync() {
    if (syncing || instance !== epoch) return;
    syncing = true;
    try {
      for (const msg of outbox()) {
        try {
          await api("/api/echo", {method: "POST", body: msg});
        } catch (error) {
          notice(`Message queued locally · ${error.message}`, true);
          break;
        }
        localStorage.setItem(key, JSON.stringify(outbox().filter(row => row.id !== msg.id)));
      }
      await heartbeat();
      const snapshot = await api("/api/echo?offset=0");
      if (instance !== epoch) return;

      const pending = outbox().map(m => ({...m, sender: id, local: true}));
      const all = [...pending, ...(snapshot.messages || [])];
      const incoming = (snapshot.messages || []).filter(m => m.sender !== id && m.recipient === channel);
      const ids = incoming.filter(m => !m.acknowledged).map(m => m.id);
      if (ids.length) await api("/api/echo/received", {method: "POST", body: {ids}});

      let shown = all;
      if (filterView === "queued") shown = all.filter(m => !m.acknowledged);
      else if (filterView === "emergency") shown = all.filter(m => m.priority === "Emergency" || m.packet);

      const listEl = $("#msg-thread");
      if (!shown.length) {
        listEl.innerHTML = '<p class="muted">No messages in this view.</p>';
        return;
      }
      listEl.innerHTML = shown.map(m => {
        const isYou = m.sender === id || m.channel === channel;
        const senderLabel = m.sender === id ? "You (Ground)" : (m.sender === "handheld" ? "Crew Handheld" : escape(m.sender_name || m.channel || "Crew"));
        const delivery = m.acknowledged
          ? statusPill("Acknowledged (Shared Backend)", "acknowledged")
          : m.local
            ? statusPill("Queued (Browser Outbox)", "warning")
            : m.attempted_at
              ? statusPill("Transmitted · Awaiting Ack", "ok")
              : statusPill("Queued on Server", "warning");
        const canAck = !isYou && !m.acknowledged && !m.local;
        return `<div class="bubble ${isYou ? "you" : ""}">
          <div class="actions" style="justify-content:space-between; margin:0 0 6px">
            <strong>${senderLabel} ${m.priority === "Emergency" ? statusPill("Emergency", "emergency") : ""}</strong>
            <span>${delivery}</span>
          </div>
          <div>${m.packet ? escape(`${m.packet.type} Report: ${m.packet.name || ""}`) : escape(m.body)}</div>
          <div class="actions" style="justify-content:space-between; margin:6px 0 0">
            <time class="small muted">${escape(date(m.at))}</time>
            ${canAck ? `<button type="button" data-ack="${escape(m.id)}">Acknowledge Receipt</button>` : ""}
          </div>
        </div>`;
      }).join("");

      listEl.querySelectorAll("[data-ack]").forEach(btn => btn.onclick = async () => {
        try { await api(`/api/echo/${btn.dataset.ack}/ack`, {method: "POST"}); await sync(); }
        catch (err) { notice(err.message, true); }
      });
    } finally { syncing = false; }
  }

  if (!display(`${heading("Messages", "Two-way crew messaging. Queued messages persist across outages.")}
    <div class="stack">
      ${panel("Conversation", `
        <div class="tabs">
          <button type="button" class="tab-btn" data-tab="all" aria-pressed="true">Conversation</button>
          <button type="button" class="tab-btn" data-tab="queued" aria-pressed="false">Queued</button>
          <button type="button" class="tab-btn" data-tab="emergency" aria-pressed="false">Emergency Reports</button>
        </div>
        <div id="msg-thread" class="chat"><p class="muted">Loading messages…</p></div>
        <form id="echo-send" class="stack">
          <label>Message to Crew Handheld<textarea name="body" maxlength="1000" placeholder="Type a message or instruction for the crew..." required></textarea></label>
          <div class="actions">
            <button type="submit" class="primary">Send</button>
            ${action("Send Check-in", "echo-check")}
          </div>
        </form>`)}
    </div>`, instance)) return;

  view.querySelectorAll("[data-tab]").forEach(btn => btn.onclick = () => {
    filterView = btn.dataset.tab;
    view.querySelectorAll("[data-tab]").forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
    sync();
  });

  const sendBody = async body => {
    if (!body.trim()) throw new Error("Enter a message.");
    const msg = {recipient: "handheld", body: body.trim(), priority: "Normal", channel, id: stableId(), at: Date.now() / 1000};
    localStorage.setItem(key, JSON.stringify([...outbox(), msg]));
    $("#echo-send textarea").value = "";
    try { await sync(); } catch { notice("Saved to outbox. Will send when UNO Q is reachable.", true); }
  };

  handler("#echo-send", e => sendBody(formData(e.target).body), "submit");
  handler("#echo-check", () => sendBody("Ground control check-in."));
  refresh(sync, 3200, instance);
  await sync();
}

// 5. INCIDENTS (Active Incident + Chronological Readable Black Box)
async function incidents(instance) {
  async function reload() {
    const [ag, ov] = await Promise.all([api("/api/aegis"), api("/api/overview")]);
    if (instance !== epoch) return;
    const tl = ag.timeline?.events || [];
    const evs = ov.events || [];
    const frozen = Boolean(ag.blackout_frozen || ov.blackout_frozen);

    $("#incident-body").innerHTML = `
      ${panel("Active Emergency", `
        ${frozen ? `<p>${statusPill("Blackout — Last Received State", "elevated")}</p>` : ""}
        <p class="metric">${escape(ag.incident_id && ag.state!=="Resolved" ? `${ag.severity}: ${ag.title || "Active Incident"}` : "No Active Emergencies")}</p>
        ${ag.incident_id && ag.state!=="Resolved" ? `<p class="metric">Next · ${escape(ag.recommended_action || "Review incident")}</p>
        <p>${escape(ag.anomalies?.[0]?.detail || "Review available readings.")}</p>` :
        `<p>Position · ${escape(ag.capabilities?.navigation || "Unknown")} / Link · ${escape(ag.capabilities?.echo || "Unknown")} / Resources · ${escape(ag.capabilities?.resources || "Unknown")}</p>`}
        <p>Response State: <strong>${escape(ag.state || "Normal")}</strong> · Crew Checklist: ${ag.checklist_done || 0} of ${ag.checklist_total || 0} confirmed</p>
        <p>Emergency Report: <strong>${escape(ag.echo_state || "None prepared")}</strong></p>
        <p class="small muted">Only crew on the physical handheld can confirm safety checklist steps.</p>
        ${control && !frozen ? `<div class="actions">
          ${ag.report_id && ["Queued locally","Transmission attempted"].includes(ag.echo_state) ? '<button type="button" class="primary" id="mc-ack">Acknowledge Report Receipt</button>' : ""}
          ${ag.incident_id && ag.state !== "Resolved" && ag.echo_state==="Delivered / Acknowledged" ? '<button type="button" id="mc-resolve">Close Coordinated Incident</button>' : ""}
        </div>
        <form id="mc-inst" class="stack"><label>Send Ground Instruction<input name="instruction" maxlength="300" placeholder="Proceed to secondary stowage..." required></label><button type="submit">Send Instruction</button></form>` : ""}`)}
      ${panel("Mission History", tl.length ? `<ol class="list">${tl.map(e => `<li><time>${escape(date(e.at))}</time>
        <div><strong>${escape(readableEventKind(e.kind))}${e.is_simulated ? " [Simulated]" : ""}</strong> · ${escape(e.detail)}</div></li>`).join("")}</ol>` : cleanTimeline(evs.slice(0, 12), false))}
      <details><summary>Technical Details (${evs.length} raw events)</summary>
        <p class="small muted">Incident ID: ${escape(ag.incident_id || "None")} · Procedure ID: ${escape(ag.procedure?.contingency_id || "None")}</p>
        ${cleanTimeline(evs, true)}
      </details>`;

    if ($("#mc-ack")) $("#mc-ack").onclick = async () => { await api("/api/aegis/action", {method: "POST", body: {action: "acknowledge"}}); await reload(); notice("Report receipt acknowledged."); };
    if ($("#mc-resolve")) $("#mc-resolve").onclick = async () => { if (!confirm("Confirm the incident has been resolved?")) return; await api("/api/aegis/action", {method: "POST", body: {action: "resolve"}}); await reload(); notice("Incident closed."); };
    if ($("#mc-inst")) $("#mc-inst").onsubmit = async e => {
      e.preventDefault();
      await api("/api/aegis/action", {method: "POST", body: {action: "send_instruction", instruction: formData(e.target).instruction}});
      e.target.reset();
      notice("Instruction sent to handheld.");
    };
  }
  if (!display(`${heading("Incidents", "Active emergency coordination and readable mission history.")}<div id="incident-body" class="stack"></div>`, instance)) return;
  await reload();
  refresh(reload, 4000, instance);
}

// 6. SETTINGS (Devices, Security, Training Simulator, Advanced Diagnostics)
async function settings(instance) {
  async function reload() {
    const [sys, ov, sim] = await Promise.all([api("/api/system"), api("/api/overview"),
      control ? api("/api/exercise",{method:"POST",body:{action:"status"}}) : null]);
    if (instance !== epoch) return;
    const simControls = !control ? "" : panel("Analog training / isolated", sim.active ? `
      <p>${statusPill(sim.offline ? "Exercise link offline" : "Exercise link enabled",sim.offline?"elevated":"ok")}
      ${escape(sim.title || "Expedition started")} · ${escape(sim.state)} · ${escape(sim.delivery)}</p>
      <p>Use the handheld to verify the incident and review each step. Navigation and live communications remain separate.</p>
      <div class="actions">
        <button data-sim="warning">Resource warning</button>
        <button data-sim="blackout">Communication blackout</button>
        <button data-sim="restore">Restore link</button>
        <button data-sim="refill">Restore resources</button>
        <button class="danger" data-sim="reset">End and archive</button>
      </div>
      ${sim.report ? `<h3>Received exercise report</h3><p>${escape(sim.report.observed_fault)}</p>
      <button class="primary" data-sim="ack">Acknowledge receipt</button>` : ""}
      <ol>${sim.events.map(e=>`<li>${date(e.at)} · ${escape(e.kind.replaceAll("_"," ").toLowerCase())} — ${escape(e.detail)}</li>`).join("")}</ol>
      ` : ov.mission?.mission_id === "LUNA-07" ? '<button class="primary" data-sim="start">Start expedition</button>' :
      '<p>Import and deploy the signed training mission from <a href="#mission">Mission</a> first.</p>');

    $("#settings-body").innerHTML = `
      ${simControls}
      ${panel("Connected Devices", `<ul class="list">${(sys.devices || []).map(d => `<li><strong>${escape(d.name)}</strong> · ${escape(d.channel === "control" ? "Ground Control" : "Crew")} · ${d.connected ? statusPill("Connected", "ok") : statusPill("Offline", "muted")}
        ${control ? `<button type="button" class="danger" data-revoke="${escape(d.id)}">Revoke</button>` : ""}</li>`).join("") || "<li>No paired devices.</li>"}</ul>`)}
      ${panel("Security and Pairing", `<p>This browser is paired as <strong>${escape(identity.name)}</strong> (${escape(identity.channel === "control" ? "Ground Control" : "Crew Observer")}).</p>
        <p class="small muted">To pair another browser, run <code>.venv/bin/python exo_pair_cli.py</code> on UNO Q or open Pairing on the handheld.</p>`)}
      <details><summary>Advanced Diagnostics</summary>
        <p>Application: ${escape(sys.application)} · RAM: ${sys.memory ? `${bytes(sys.memory.used)} / ${bytes(sys.memory.total)}` : "Unavailable"} · Storage: ${bytes(sys.storage?.free)} free</p>
        <p>AI Worker: ${escape(sys.worker?.status || "Unavailable")} · Compass: ${sys.compass?.available ? "Ready" : "Unavailable"}</p>
      </details>`;

    view.querySelectorAll("button[data-sim]").forEach(btn => btn.onclick = async () => {
      try {
        if (btn.dataset.sim==="reset" && !confirm("Archive this training run and return handheld panels to live data?")) return;
        btn.disabled=true;
        await api("/api/exercise", {method:"POST", body:{action:btn.dataset.sim,receipt:sim.report?.id}});
        await reload();
        notice(`Simulator: ${btn.textContent} applied.`);
      } catch (err) { notice(err.message, true); }
    });
    view.querySelectorAll("[data-revoke]").forEach(btn => btn.onclick = async () => {
      if (!confirm("Revoke this browser session?")) return;
      await api(`/api/devices/${btn.dataset.revoke}`, {method: "DELETE"});
      await reload();
    });
  }
  if (!display(`${heading("Settings", "Connected devices, security, training simulator, and diagnostics.")}<div id="settings-body" class="stack"></div>`, instance)) return;
  await reload();
  refresh(reload, 6000, instance);
}

$("nav").innerHTML = sections.map(([id, title, icon]) => `<a href="#${id}"><span aria-hidden="true">${icon}</span>${escape(title)}</a>`).join("");
$("#mobile-nav").innerHTML = options(sections.map(([id, title]) => [id, title]));
$("#mobile-nav").addEventListener("change", e => { location.hash = e.target.value; });
window.addEventListener("hashchange", route);
window.addEventListener("offline", () => online(false));
const handoff = location.hash.startsWith("#handoff=") ? location.hash.slice(9) : "";
if (handoff) history.replaceState(null, "", location.pathname);
const bootSession = handoff ? api("/api/session/redeem", {method: "POST", body: {key: handoff}}) : api("/api/session");
bootSession.then(user => { identity = user; return route(); }).catch(error => {
  showPair();
  if (handoff) notice(error.message, true);
});
