// Copyright IBM Corp. 2026
// SPDX-License-Identifier: Apache-2.0

// The DecideSQL demo interface: four views over one engine, on IBM's Carbon Design System.
// The guided tour (tour.js) drives it through window.DecideSQL; keep those names stable.
import { legend, lineChart } from "/static/charts.js";
import { icon } from "/static/icons.js";
import { highlight } from "/static/sqlhl.js";

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const ok = (x) => x != null && isFinite(x);
const f2 = (x) => (ok(x) ? (+x).toFixed(2) : "–");
const f3 = (x) => (ok(x) ? (+x).toFixed(3) : "–");
const n0 = (x) => (ok(x) ? Math.round(x).toLocaleString() : "–");
const n1 = (x) => (ok(x) ? (+x).toFixed(1) : "–");
const pct = (x) => (ok(x) ? `${Math.round(100 * x)}%` : "–");
const usd = (x) => (x == null ? "–" : x < 0.01 ? "< $0.01" : "$" + (+x).toFixed(2));
const big = (x) => (x == null ? "–" : x >= 1e6 ? (x / 1e6).toFixed(1) + "M" : x >= 1e3 ? (x / 1e3).toFixed(1) + "K" : n0(x));
const plural = (n, w, ws = w + "s") => `${n0(n)} ${n === 1 ? w : ws}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const COLORS = { blue: "#0f62fe", teal: "#009d9a", gray: "#8d8d8d", magenta: "#d02670", purple: "#8a3ffc", orange: "#eb6200", hosted: "#9f1853" };

export const S = {
  meta: null, domain: "vehicles", decider: "pplx-decider", labels: "data", reference: "data", panel: "ask",
  ask: { result: null, prev: null, key: null, threshold: 0.5, explain: null, explainOpen: false },
  calib: { items: [], seed: 1, owner: null, alias: null }, plan: { session: null, view: null },
  who: { labels: "data", reference: "data", game: null }, session: { calls: 0, ms: null, lastCalls: null },
  ownPredicates: new Set(), yours: false, health: {},
};

// ------------------------------------------------------------------------------------------------ Carbon pieces
const tag = (text, kind = "gray", cls = "") => `<span class="cds--tag cds--tag--sm cds--tag--${kind} ${cls}"><span class="cds--tag__label">${text}</span></span>`;
const kpi = (v, l, cls = "", extra = "") => `<div class="kpi ${extra}"><span class="v ${cls}">${v}</span><span class="l">${l}</span></div>`;
const cmd = (c) => `<div class="cmd"><span>${esc(c)}</span><button type="button" data-copy="${esc(c)}" title="Copy">${icon("copy", 16)}</button></div>`;
function notice(kind, title, sub = "", close = true) {
  const ic = { error: "error--filled", warning: "warning--filled", info: "information--filled", success: "checkmark--filled" }[kind];
  return `<div class="cds--inline-notification cds--inline-notification--low-contrast cds--inline-notification--${kind}" role="status" style="max-width:none;margin:0">
    <div class="cds--inline-notification__details">${icon(ic, 20, "cds--inline-notification__icon")}
      <div class="cds--inline-notification__text-wrapper"><div class="cds--inline-notification__title">${title}</div>
      ${sub ? `<div class="cds--inline-notification__subtitle">${sub}</div>` : ""}</div></div>
    ${close ? `<button class="cds--inline-notification__close-button" type="button" aria-label="Close" data-close>${icon("close", 20, "cds--inline-notification__close-icon")}</button>` : ""}</div>`;
}
function toast(msg, { kind = "error", title } = {}) {
  const ic = { error: "error--filled", warning: "warning--filled", info: "information--filled", success: "checkmark--filled" }[kind];
  const t = document.createElement("div");
  t.className = `cds--toast-notification cds--toast-notification--low-contrast cds--toast-notification--${kind}`;
  t.setAttribute("role", "alert");
  t.innerHTML = `${icon(ic, 20, "cds--toast-notification__icon")}<div class="cds--toast-notification__details">
    <div class="cds--toast-notification__title">${esc(title || (kind === "error" ? "Something went wrong" : "Note"))}</div>
    <div class="cds--toast-notification__subtitle">${esc(msg)}</div></div>
    <button class="cds--toast-notification__close-button" type="button" aria-label="Close">${icon("close", 20, "cds--toast-notification__close-icon")}</button>`;
  t.querySelector("button").onclick = () => t.remove();
  $("#toasts").appendChild(t);
  setTimeout(() => t.remove(), 9000);
}
function busy(btn, on, label = "Working") {
  if (!btn) return;
  if (on) {
    btn._html = btn.innerHTML; btn.disabled = true;
    btn.innerHTML = `${label}<span class="cds--btn__icon" style="display:inline-flex"><span class="cds--loading cds--loading--small" style="width:1rem;height:1rem"><svg class="cds--loading__svg" viewBox="0 0 100 100"><circle class="cds--loading__background" cx="50%" cy="50%" r="42"></circle><circle class="cds--loading__stroke" cx="50%" cy="50%" r="42"></circle></svg></span></span>`;
  } else if (btn._html) { btn.innerHTML = btn._html; btn.disabled = false; btn._html = null; }
}
function openModal(label, heading, body) {
  $("#modal-label").textContent = label; $("#modal-heading").textContent = heading; $("#modal-body").innerHTML = body;
  $("#modal").classList.add("is-visible"); $("#modal .cds--modal-container").focus();
}
const closeModal = () => $("#modal").classList.remove("is-visible");

// ------------------------------------------------------------------------------------------------ api
export async function api(path, body, { notify = true } = {}) {
  let r, d;
  try {
    r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    d = await r.json();
  } catch (e) {
    const msg = "The DecideSQL server does not answer. Is `decide-sql demo` still running?";
    if (notify) toast(msg, { title: "Connection lost" });
    throw new Error(msg);
  }
  if (d && d.error) { if (notify) toast(d.error); const e = new Error(d.error); e.server = true; throw e; }
  return d;
}
const dom = () => S.meta.domains[S.domain];
const deciderMeta = (n) => dom().deciders.find((d) => d.name === n) || { label: n };
const refLabel = (n) => (dom().references.find((r) => r.name === n) || { label: n }).label;
const baseDecider = () => (S.decider.startsWith("cascade:") ? S.decider.slice(8).split(">")[0] : S.decider);

// ------------------------------------------------------------------------------------------------ top bar
function fillSelect(sel, items, value) {
  sel.innerHTML = items.map((x) => x.group !== undefined
    ? `<optgroup label="${esc(x.group)}">${x.items.map((i) => `<option value="${esc(i.value)}"${i.disabled ? " disabled" : ""}>${esc(i.label)}</option>`).join("")}</optgroup>`
    : `<option value="${esc(x.value)}"${x.disabled ? " disabled" : ""}>${esc(x.label)}</option>`).join("");
  if (value != null && [...sel.options].some((o) => o.value === value && !o.disabled)) sel.value = value;
}
const FAMILIES = [["decision model", "Decision models"], ["small model", "Small models"], ["open LLM", "Open LLMs"],
  ["hosted LLM", "Hosted LLMs"], ["cascade", "Cascades (decision model, then an LLM)"], ["live", "Live only"]];
const LABEL_SOURCES = [{ value: "none", label: "None (raw probabilities)" }, { value: "data", label: "200 of the data's labels" },
  { value: "text", label: "200 texts read (text reference)" }];
function fillTop() {
  const d = dom();
  fillSelect($("#domain"), [...Object.entries(S.meta.domains).map(([k, v]) => ({ value: k, label: v.label })),
    ...S.meta.unavailable.map((u) => ({ value: u.key, label: `${u.label} (not downloaded)`, disabled: true }))], S.domain);
  fillSelect($("#decider"), FAMILIES.map(([f, g]) => ({ group: g, items: d.deciders.filter((x) => x.family === f)
    .map((x) => ({ value: x.name, label: x.label + (x.params ? ` · ${x.params}` : "") + (x.live ? " · live" : "") })) }))
    .filter((g) => g.items.length), S.decider);
  S.decider = $("#decider").value;
  fillSelect($("#labels"), [...LABEL_SOURCES, ...(S.yours ? [{ value: "yours", label: "Your labels" }] : [])], S.labels);
  S.labels = $("#labels").value;
  fillSelect($("#reference"), d.references.map((r) => ({ value: r.name, label: cap(r.label) })), S.reference);
  S.reference = $("#reference").value;
  $("#about").innerHTML = `${icon("information", 16)}<span><b>${esc(d.label)}:</b> ${esc(d.about)}.</span>`;
  $("#about").title = `${d.about}. ${cap(d.reference_help)}.`;
  $("#reference").title = `${cap(d.reference_help)}.`;
}
const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
export function setTop({ domain, decider, labels, reference } = {}) {
  if (domain && domain !== S.domain && S.meta.domains[domain]) { S.domain = domain; onDomain(); }
  if (decider) S.decider = decider;
  if (labels) S.labels = labels;
  if (reference) S.reference = reference;
  fillTop();
  status();
}

function onDomain() {
  const d = dom();
  fillTop();
  fillSelect($("#example"), d.examples.map((e, i) => ({ value: String(i), label: e.title })), "0");
  setSQL(d.examples[0].sql);
  S.ask.result = S.ask.prev = null; S.ask.key = null; S.ask.explain = null; S.ask.lastSql = null;
  $("#ask-table").innerHTML = askEmptyTable(); $("#ask-summary").innerHTML = ""; $("#ask-thresh").innerHTML = ""; $("#ask-notice").innerHTML = "";
  $("#explain-card").classList.add("hidden");
  lineageEmpty();
  S.calib.items = []; S.calib.alias = null;
  fillCalib(); fillWho(); fillPlan();
}

// ------------------------------------------------------------------------------------------------ editor
export function setSQL(sql) { $("#sql").value = sql; renderHL(); }
const knownAtoms = () => new Set(dom().atoms);
function renderHL() { $("#sql-hl").innerHTML = highlight($("#sql").value, knownAtoms()); fitEditor(); }
function fitEditor() { $("#editor").style.height = "auto"; $("#editor").style.height = Math.max(120, $(".editor pre").scrollHeight) + "px"; }
const aliases = (sql) => [...sql.matchAll(/decide(?:_raw)?\(\s*[\w.]+\s*,\s*'([^']+)'/g)].map((m) => m[1]);

// ------------------------------------------------------------------------------------------------ 1. ask
function askEmptyTable() {
  return `<div class="empty" style="padding:2rem 1.5rem">${icon("sql", 32, "big-ico")}<h4>No results yet</h4>
    Press <b>Run query</b> to run the example, or edit the SQL: any phrase in <code>decide(text, '…')</code> is a predicate.</div>`;
}
function lineageEmpty(msg) {
  $("#lineage").innerHTML = `<div class="empty">${icon("flow", 32, "big-ico")}<h4>${msg || "Why is it an answer?"}</h4>
    <ol><li><b>Explain</b> lists the decisions a query needs, how many are already stored, and what they would cost on each decider.</li>
    <li><b>Run</b> the query: each answer carries its probability, with the expected errors of the whole set.</li>
    <li><b>Click an answer</b> to read the texts behind it, the decider's probability for each, and what every reference says.</li>
    <li>Change the <b>reference</b> in the bar above to score the same answers against a different notion of right.</li></ol></div>`;
}
export async function explain(show = true) {
  const r = await api("/api/explain", { domain: S.domain, decider: S.decider, sql: $("#sql").value }, { notify: false })
    .catch((e) => { askError(e); throw e; });
  S.ask.explain = r;
  if (show) renderExplain(r);
  return r;
}
function askError(e) {
  if (!e.server) return;
  $("#ask-notice").innerHTML = notice("error", "The query failed", esc(e.message));
}
function renderExplain(r) {
  const card = $("#explain-card");
  const cur = baseDecider();
  const open = S.ask.explainOpen;
  const rows = r.cost.map((c) => `<tr class="${c.decider === cur ? "sel" : ""}"><td>${esc(c.label)}${c.params ? ` <span class="muted">${esc(c.params)}</span>` : ""} ${c.laptop ? tag("laptop", "cool-gray") : ""}${c.live ? " " + tag("live", "green") : ""}</td>
    <td class="num">${n0(c.recorded)} / ${n0(r.decisions)}</td><td class="num">${big(c.tokens)}</td><td class="num">${usd(c.usd)}</td></tr>`).join("");
  const todo = r.missing ? (r.live ? `to decide live on ${esc(r.label)}` : `missing: ${esc(r.label)} has no live endpoint`) : `to decide on ${esc(r.label)}`;
  card.innerHTML = `<div class="explain-grid">
      ${kpi(n0(r.decisions), `decisions needed: ${plural(r.texts, dom().text_noun || "text")} × ${plural(r.questions.length, "predicate")}${r.cascade ? ` (the first decider's; the LLM's share depends on the probabilities)` : ""}`)}
      ${kpi(n0(r.recorded), "in the store: free", r.recorded ? "good" : "")}
      ${kpi(n0(r.missing), todo, r.missing ? "warn" : "")}
      <button class="cds--btn cds--btn--ghost cds--btn--sm" id="explain-toggle" type="button">${open ? "Hide cost" : "Cost per decider"}${icon(open ? "arrow--up" : "arrow--down", 16, "cds--btn__icon")}</button>
    </div>
    <div class="explain-more ${open ? "" : "hidden"}"><table class="cds--data-table cds--data-table--xs cost"><thead><tr><th><div class="cds--table-header-label">Decider</div></th><th class="num"><div class="cds--table-header-label">In its store</div></th><th class="num"><div class="cds--table-header-label">Tokens from scratch</div></th><th class="num"><div class="cds--table-header-label">Cost from scratch</div></th></tr></thead><tbody>${rows}</tbody></table></div>`;
  card.classList.remove("hidden");
  $("#explain-toggle").onclick = () => { S.ask.explainOpen = !S.ask.explainOpen; renderExplain(r); };
}
export function explainOpen(v) { S.ask.explainOpen = v; if (S.ask.explain) renderExplain(S.ask.explain); }

export async function runQuery({ quiet = false } = {}) {
  const sql = $("#sql").value;
  $("#ask-notice").innerHTML = "";
  aliases(sql).filter((a) => !knownAtoms().has(a)).forEach((a) => S.ownPredicates.add(a));
  busy($("#run"), true, "Running");
  try {
    const ex = await explain(!quiet || S.ask.explain?.missing);
    if (ex.missing > 0) {
      renderExplain(ex);
      if (!ex.live) { noLiveNotice(ex); return; }
      if (!(await liveRun(sql))) return;
    }
    await ask();
  } catch (e) { /* shown already */ } finally { busy($("#run"), false); }
}
function noLiveNotice(ex) {
  const live = dom().deciders.filter((d) => d.live);
  const online = live.filter((d) => S.health[d.name]?.ok);
  const laptop = live.find((d) => d.name === "nli-deberta");
  const pick = online.length
    ? `<div style="display:flex;gap:.5rem;flex-wrap:wrap;margin-top:.5rem">${online.map((d) => `<button type="button" class="cds--btn cds--btn--primary cds--btn--sm" data-use-decider="${esc(d.name)}">Decide live on ${esc(d.label)}</button>`).join("")}</div>`
    : laptop ? `The laptop decider is configured but not running. Start it in a second terminal (or restart with <code>decide-sql demo --live</code>); the light in the header turns green when it is ready:${cmd("decide-sql serve")}`
      : `No live decider is configured. Restart the demo with the laptop decider:${cmd("decide-sql demo --live")}`;
  $("#ask-notice").innerHTML = notice("warning", `${n0(ex.missing)} decisions are not recorded for ${esc(ex.label)}`,
    `A predicate of your own needs a live decider: ${esc(ex.label)} can answer only what it has recorded. ${pick}`);
}

async function liveRun(sql) {
  const box = $("#progress");
  let job;
  try {
    ({ job } = await api("/api/run", { domain: S.domain, decider: S.decider, sql, pack: true }, { notify: false }));
  } catch (e) {
    const laptop = baseDecider() === "nli-deberta";
    $("#ask-notice").innerHTML = notice("warning", "The live decider does not answer", esc(e.message) + (laptop ? cmd("decide-sql serve") : ""));
    return false;
  }
  box.classList.remove("hidden");
  const t0 = performance.now();
  let ok_ = false;
  for (;;) {
    const j = await api(`/api/job/${job}`);
    const frac = j.total ? j.done / j.total : 0;
    const rate = j.done && j.elapsed ? j.done / j.elapsed : null;
    box.innerHTML = `<div class="cds--progress-bar cds--progress-bar--big">
      <div class="cds--progress-bar__label"><span class="cds--progress-bar__label-text">Deciding ${plural(j.total, "text")} live on ${esc(j.decider)}</span></div>
      <div class="cds--progress-bar__track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(100 * frac)}"><div class="cds--progress-bar__bar" style="transform:scaleX(${frac})"></div></div>
      <div class="cds--progress-bar__helper-text">${n0(j.done)} of ${n0(j.total)} done${rate ? ` · ${rate.toFixed(0)} texts/s` : ""} · ${((performance.now() - t0) / 1000).toFixed(1)} s</div></div>`;
    if (j.state === "done") {
      S.session.calls += j.result.fetched; S.ask.liveCalls = j.result.fetched; ok_ = true;
      if (j.result.failed) $("#ask-notice").innerHTML = notice("warning", `${n0(j.result.failed)} decisions could not be made`, "The decider did not answer them; they are NULL in the answer, never a no.");
      break;
    }
    if (j.state === "error") { $("#ask-notice").innerHTML = notice("error", "The live run failed", esc(j.error)); break; }
    if (j.state === "unknown") break;
    await sleep(300);
  }
  setTimeout(() => box.classList.add("hidden"), 2500);
  return ok_;
}

export async function ask() {
  const sql = $("#sql").value;
  if (sql !== S.ask.lastSql) {        // a different query: forget the selected answer and the previous result
    S.ask.lastSql = sql; S.ask.key = null; S.ask.result = null;
    lineageEmpty("Click an answer");
    $("#ask-table").scrollTop = 0;
  }
  let r;
  try {
    r = await api("/api/ask", { domain: S.domain, decider: S.decider, labels: S.labels, reference: S.reference,
      sql, threshold: S.ask.threshold }, { notify: false });
  } catch (e) { askError(e); throw e; }
  S.ask.prev = S.ask.result; S.ask.result = r;
  // the decisions a live run made for this query count as its model calls (they happen before DuckDB runs it)
  r.summary.model_calls += S.ask.liveCalls || 0; S.ask.liveCalls = 0;
  S.session.ms = r.summary.ms; S.session.lastCalls = r.summary.model_calls;
  renderAsk();
  status();
  if (S.ask.key && r.rows.some((x) => x.key === S.ask.key)) showLineage(S.ask.key, false);
  return r;
}

function renderAsk() {
  const r = S.ask.result; if (!r) return;
  const s = r.summary, t = S.ask.threshold;
  const k = [];
  const notes = [];
  if (s.kind === "set") {
    k.push(kpi(n0(s.answers), `answers (P &gt; ${t.toFixed(2)})`),
      kpi(n1(s.expected_errors), "expected errors"),
      kpi(f2(s.expected_precision), "expected precision"),
      kpi(f2(s.recall_estimate), `<span title="expected answers in the set ÷ expected answers in all: a ratio of expected counts, not the expected recall">recall estimate</span>`));
    if (s.unknown) k.push(kpi(n0(s.unknown), "answers unknown: they rest on a missing decision", "warn"));
    if (s.errors != null) k.push(kpi(n0(s.errors), `errors vs ${esc(s.reference_label)} (${n0(s.fp)} extra, ${n0(s.fn)} missed)${s.evaluated < r.rows.length ? `, over the ${n0(s.evaluated)} answers known on both sides` : ""}`, s.errors <= s.expected_errors * 1.2 ? "good" : "bad", "wide"));
  } else if (s.kind === "value") {
    k.push(kpi(n0(s.rows), "groups"));
    if (s.unknown) k.push(kpi(n0(s.unknown), "groups unknown: they rest on a missing decision", "warn"));
    if (s.rel_error != null) k.push(kpi(f3(s.rel_error), `relative error vs ${esc(s.reference_label)}${s.evaluated < r.rows.length ? `, over ${n0(s.evaluated)} groups` : ""}`, "", "wide"));
    if (s.covered != null) k.push(kpi(pct(s.covered), "references inside the 95% interval"));
  } else k.push(kpi(n0(s.rows), "rows"));
  k.push(kpi(n0(s.model_calls), "model calls", s.model_calls ? "blue" : ""), kpi(`${n0(s.ms)} ms`, "query time"));
  if (s.band_hits) k.push(kpi(n0(s.band_hits), "decisions sent to the LLM"));
  if (s.missing) notes.push(notice("warning", `${n0(s.missing)} decisions are missing or refused (in the whole query)`, "A missing decision is NULL, never a no: every answer that rests on one is unknown.", false));
  if (s.reference_note) notes.push(notice("info", "About the reference", esc(s.reference_note), false));
  let curveHtml = "";
  if (s.kind === "set" && s.curve) {
    const C = s.curve;
    const ser = [{ name: "expected precision", color: COLORS.blue, points: C.map((c) => [c.threshold, c.expected_precision]) },
      { name: "recall estimate", color: COLORS.teal, points: C.map((c) => [c.threshold, c.recall_estimate]) }];
    if (C[0].precision != null) ser.push({ name: "precision", color: COLORS.blue, dash: "4 3", width: 1.5, points: C.map((c) => [c.threshold, c.precision]) },
      { name: "recall", color: COLORS.teal, dash: "4 3", width: 1.5, points: C.map((c) => [c.threshold, c.recall]) });
    curveHtml = `<div class="tile thresh"><div class="lab"><span>Threshold on P(answer)</span><b>${t.toFixed(2)}</b></div>
      <input id="thresh" type="range" min="0.05" max="0.95" step="0.05" value="${t}" aria-label="Threshold on the answer probability">
      ${lineChart({ width: 260, height: 92, series: ser, marker: t, pad: { l: 28, r: 6, t: 6, b: 18 }, xTicks: [0, 0.5, 1], yTicks: [0, 0.5, 1] })}
      ${legend([[COLORS.blue, "precision"], [COLORS.teal, "recall"]])}<div class="helper" style="margin-top:-.25rem">solid: expected precision, recall estimate · dashed: actual</div></div>`;
  }
  $("#ask-summary").innerHTML = `<div class="chips kpis">${k.join("")}</div>` +
    (notes.length ? `<div class="notes" style="margin-top:.75rem">${notes.join("")}</div>` : "");
  $("#ask-thresh").innerHTML = curveHtml;
  const slider = $("#thresh");
  if (slider) slider.oninput = (e) => { S.ask.threshold = +e.target.value; ask().catch(() => {}); };
  renderAskTable();
}

const th = (c, cls = "") => `<th class="${cls}"><div class="cds--table-header-label">${c}</div></th>`;
function renderAskTable() {
  const r = S.ask.result, s = r.summary, t = S.ask.threshold;
  const prevIn = new Map((S.ask.prev?.rows || []).map((x) => [x.key, x.in]));
  const show = r.columns.map((c, i) => [c, i]).filter(([c]) => !["p", "expected", "var"].includes(c));
  let head = th("#") + show.map(([c]) => th(esc(c))).join("");
  let body = "";
  if (!r.rows.length) {
    $("#ask-table").innerHTML = `<div class="empty" style="padding:1.5rem">The query returned no rows.</div>`;
    return;
  }
  if (s.kind === "set") {
    head += th("Answer probability") + th(s.reference ? "Against the reference" : "");
    body = r.rows.slice(0, 400).map((x, i) => {
      const changed = S.ask.prev && prevIn.has(x.key) && prevIn.get(x.key) !== x.in;
      const v = x.ref == null || x.in == null ? "" : x.in === x.ref ? `<span class="ok" title="agrees with the reference">${icon("checkmark--filled", 16)}</span>` : `<span class="bad" title="disagrees with the reference">${icon("misuse", 16)}</span>`;
      return `<tr class="click${x.key === S.ask.key ? " sel" : ""}${changed ? " flash" : ""}" data-key="${esc(x.key)}"><td class="idx">${i + 1}</td>
        ${show.map(([, j]) => `<td>${esc(fmtCell(x.cells[j]))}</td>`).join("")}
        <td>${x.p == null ? `<span class="muted" title="the answer rests on a missing decision">unknown</span>` : `<div class="pcell"><div class="pbar ${x.in ? "" : "out"}"><i style="width:${(100 * x.p).toFixed(1)}%"></i><span class="t" style="left:${100 * t}%"></span></div><b>${f2(x.p)}</b></div>`}</td>
        <td><span class="verdict">${x.in == null ? tag("unknown", "gray") : x.in ? tag("in", "green") : tag("out", "gray")}${v}${x.ref != null && x.in != null && x.in !== x.ref ? `<span class="helper">reference: ${x.ref ? "in" : "out"}</span>` : ""}</span></td></tr>`;
    }).join("");
  } else if (s.kind === "value") {
    const max = Math.max(...r.rows.map((x) => Math.max(x.hi ?? x.value ?? 0, x.ref_value ?? 0)), 1);
    head += th("Expected", "num") + th(`95% interval · <span style="color:var(--purple-70)">reference</span>`) + th("Reference", "num");
    body = r.rows.slice(0, 400).map((x, i) => `<tr class="click${x.key === S.ask.key ? " sel" : ""}" data-key="${esc(x.key)}"><td class="idx">${i + 1}</td>
      ${show.map(([, j]) => `<td>${esc(fmtCell(x.cells[j]))}</td>`).join("")}
      <td class="num"><b>${x.value == null ? `<span class="muted" title="the group rests on a missing decision">unknown</span>` : n1(x.value)}</b></td>
      <td><div class="ci">${x.lo != null ? `<span class="rng" style="left:${(100 * Math.max(0, x.lo)) / max}%;width:${(100 * (x.hi - Math.max(0, x.lo))) / max}%"></span>` : ""}
        ${x.value == null ? "" : `<span class="pt" style="left:${(100 * x.value) / max}%"></span>`}${x.ref_value != null ? `<span class="ref" style="left:${(100 * x.ref_value) / max}%"></span>` : ""}</div></td>
      <td class="num">${x.ref_value != null ? n0(x.ref_value) : "–"}</td></tr>`).join("");
  } else {
    body = r.rows.map((x, i) => `<tr><td class="idx">${i + 1}</td>${show.map(([, j]) => `<td>${esc(fmtCell(x.cells[j]))}</td>`).join("")}</tr>`).join("");
  }
  $("#ask-table").innerHTML = `<table class="cds--data-table cds--data-table--sm"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
  $$("#ask-table tr.click").forEach((tr) => (tr.onclick = () => showLineage(tr.dataset.key)));
}
const fmtCell = (v) => (typeof v === "number" && !Number.isInteger(v) ? v.toFixed(3) : v);

export async function showLineage(key, scroll = true) {
  S.ask.key = key;
  $$("#ask-table tr").forEach((tr) => tr.classList.toggle("sel", tr.dataset.key === key));
  const selTr = $$("#ask-table tr").find((x) => x.dataset.key === key);
  if (selTr && scroll) selTr.scrollIntoView({ block: "center", behavior: "smooth" });
  const r = S.ask.result;
  const row = r.rows.find((x) => x.key === key);
  const L = await api("/api/lineage", { domain: S.domain, decider: S.decider, labels: S.labels, sql: $("#sql").value, key_col: r.key, key });
  if (L.error) { $("#lineage").innerHTML = `<div class="empty">${esc(L.error)}</div>`; return; }
  const refName = S.reference;
  const refVal = (d) => refName === "data" ? d.refs.data : refName.startsWith("llm-ref:") ? (d.refs[refName.slice(8)] === "yes" ? 1 : d.refs[refName.slice(8)] === "no" ? 0 : null)
    : d.refs.text ? (refName === "lenient" ? (d.refs.text.value || d.refs.text.ambiguous ? 1 : 0) : d.refs.text.value) : null;
  const yn = (v) => (v ? "yes" : "no");
  const cards = L.decisions.map((d) => {
    const rv = refVal(d), dec = d.q != null ? (d.q >= 0.5 ? 1 : 0) : null;
    const hot = rv != null && dec != null && rv !== dec && Math.abs(d.q - 0.5) > 0.2;
    const t = d.refs.text;
    const tags = [tag(esc(d.atom), S.ownPredicates.has(d.atom) ? "magenta" : "cool-gray"),
      tag(`p ${f2(d.p)}`, "blue"), S.labels !== "none" ? tag(`calibrated ${f2(d.q)}`, "blue") : "",
      d.refs.data != null ? tag(`data: ${yn(d.refs.data)}`, "warm-gray") : "",
      t ? tag(`text: ${t.ambiguous ? "ambiguous" : esc(t.final)}`, "purple", t.ambiguous ? "tag-amber" : "") : "",
      ...["gpt-4.1", "llama-3.1-405b-token"].filter((k) => d.refs[k]).map((k) => tag(`${k === "gpt-4.1" ? "GPT-4.1" : "Llama 405B"}: ${esc(d.refs[k])}`, "magenta"))];
    const rs = (t?.reasons || []).map((x) => x.replace(/^["“]|["”]$/g, "").trim()).filter((x) => x.length > 2);
    const why = rs.length ? `<div class="why"><b>Readers:</b> ${rs.slice(0, 2).map((x) => `“${esc(x)}”`).join(" · ")}</div>` : "";
    return `<div class="dec${hot ? " hot" : ""}"><div class="meta tags">${tags.join("")}</div>
      <div class="txt">${esc(d.text.length > 420 ? d.text.slice(0, 420) + "…" : d.text)}</div>${d.ctx ? `<div class="helper" style="margin-top:.25rem">${esc(d.ctx)}</div>` : ""}${why}</div>`;
  }).join("");
  const nTexts = plural(L.items, dom().text_noun || "text");
  $("#lineage").innerHTML = `<div class="lin-head"><h2>${esc(L.label)}</h2>${row?.p != null ? `<div class="big-p"><b>${f2(row.p)}</b><span>P(answer)</span></div>` : row?.value != null ? `<div class="big-p"><b>${n1(row.value)}</b><span>expected</span></div>` : ""}</div>
    <div class="helper lin-sub">${nTexts} × ${plural(L.aliases.length, "predicate")}: ${plural(L.total, "decision")}, least certain first${L.total > L.decisions.length ? ` (first ${L.decisions.length})` : ""}. Red: the decider and the reference disagree.</div>${cards}`;
  if (scroll) $("#lineage").scrollTop = 0;
  if (scroll && stacked()) $("#lineage").scrollIntoView({ block: "start", behavior: "smooth" });
}

// ------------------------------------------------------------------------------------------------ 2. calibrate
function fillCalib() {
  const d = dom();
  const preds = [...d.atoms.map((a) => ({ value: a, label: a })), ...[...S.ownPredicates].map((a) => ({ value: a, label: `“${a}” (yours)` }))];
  const want = S.calib.alias || d.bench_atoms[0];
  fillSelect($("#calib-atom"), preds, want);
  if ($("#calib-atom").value !== S.calib.alias || !S.calib.items.length) onCalibAtom();
}
function onCalibAtom() {
  const d = dom(), a = $("#calib-atom").value;
  S.calib.alias = a; S.calib.items = [];
  $("#calib-question").innerHTML = `${icon("text--long-paragraph", 16)}<span><b>Question:</b> ${esc(d.questions[a] || `Answer yes if, according to this text, ${a}, and no otherwise.`)}</span>`;
  const qs = d.examples.filter((e) => aliases(e.sql).includes(a)).map((e) => ({ value: e.sql, label: e.title }));
  const cur = $("#sql").value;
  if (aliases(cur).includes(a) && !qs.some((q) => q.value === cur)) qs.unshift({ value: cur, label: "The query in Ask" });
  qs.push({ value: "", label: "(no query)" });
  fillSelect($("#calib-query"), qs);
  $("#calib-draw").innerHTML = `Draw texts${icon("renew", 16, "cds--btn__icon")}`;
  $("#calib-items").innerHTML = `<div class="empty" style="padding:2rem 1.5rem">${icon("calibrate", 32, "big-ico")}<h4>Calibrate ${esc(deciderMeta(baseDecider()).label)} on “${esc(a)}”</h4>
    <ol><li><b>Draw texts</b>: ${$("#calib-n").value} texts across the range of the decider's probabilities.</li>
    <li>Label each one <b>yes</b> or <b>no</b>${d.questions[a] ? " (they start with the reference's labels; change any you disagree with)" : ""}.</li>
    <li><b>Fit map</b>: the reliability diagram and the query's answers update from stored decisions, with no model call.</li></ol></div>`;
  $("#calib-rel").innerHTML = `<div class="empty">The diagram appears after you fit a map.</div>`; $("#calib-effect").innerHTML = "";
}
export async function calibDraw(seed) {
  if (seed != null) S.calib.seed = seed;
  const btn = $("#calib-draw");
  busy(btn, true, "Drawing");
  try {
    const r = await api("/api/calib/sample", { domain: S.domain, decider: S.decider, alias: $("#calib-atom").value,
      reference: S.reference, n: +$("#calib-n").value, seed: S.calib.seed });
    S.calib.items = r.items; S.calib.owner = r.decider; S.calib.hasRef = r.has_reference;
    S.calib.seed += 1;
    renderCalibItems();
    return r;
  } finally { busy(btn, false); btn.innerHTML = `Draw again${icon("renew", 16, "cds--btn__icon")}`; }
}
function renderCalibItems() {
  const n = S.calib.items.length, done = S.calib.items.filter((x) => x.label === 0 || x.label === 1).length;
  $("#calib-items").innerHTML = `<div class="calib-progress"><span><b>${done}</b> of ${n} labeled${S.calib.hasRef ? ` · started from ${esc(refLabel(S.reference))}` : ""}</span>
    <span class="helper">sorted by the decider's probability p</span></div>` +
    S.calib.items.map((it, i) => `<div class="item${it.label != null ? " labeled" : ""}"><div class="pv">${f2(it.p)}<small>p(yes)</small></div>
    <div><div class="t">${esc(it.text.length > 280 ? it.text.slice(0, 280) + "…" : it.text)}</div><div class="c">${esc(it.ctx)}</div></div>
    <div class="seg" data-i="${i}" role="group" aria-label="Label"><button type="button" class="y ${it.label === 1 ? "on" : ""}" data-v="1">Yes</button><button type="button" class="n ${it.label === 0 ? "on" : ""}" data-v="0">No</button></div></div>`).join("");
  $$("#calib-items .seg button").forEach((b) => (b.onclick = () => { const i = +b.parentElement.dataset.i; S.calib.items[i].label = +b.dataset.v; renderCalibItems(); }));
}
export async function calibLabel(i, v) { S.calib.items[i].label = v; renderCalibItems(); }
export async function calibFit() {
  const items = S.calib.items.filter((x) => x.label === 0 || x.label === 1).map((x) => ({ pos: x.pos, label: x.label, w: x.w }));
  if (!S.calib.items.length) { toast("Draw texts first, then label them.", { kind: "info", title: "Nothing to fit yet" }); return; }
  if (items.length < 4 || new Set(items.map((x) => x.label)).size < 2) { toast("Label a few more texts, with at least one yes and one no.", { kind: "info", title: "Not enough labels" }); return; }
  const btn = $("#calib-fit");
  busy(btn, true, "Fitting");
  let r;
  try {
    r = await api("/api/calib/fit", { domain: S.domain, decider: S.decider, alias: $("#calib-atom").value, items,
      reference: S.reference, labels: S.labels, query: $("#calib-query").value });
  } finally { busy(btn, false); }
  S.calib.last = r;
  const b = r.before.points.map((p) => [p.pred, p.obs]), a = r.after.points.map((p) => [p.pred, p.obs]);
  const better = r.after.ece <= r.before.ece;
  $("#calib-rel").innerHTML = lineChart({ width: 420, height: 290, xLabel: "predicted probability", yLabel: "share that is yes", diagonal: true,
    series: [{ name: "before", color: COLORS.gray, points: b, dots: 4 }, { name: `after ${r.labels} labels`, color: COLORS.blue, points: a, dots: 4 }] }) +
    legend([[COLORS.gray, "before"], [COLORS.blue, `after ${r.labels} labels`], ["#8d8d8d", "perfect calibration", "dash"]]) +
    `<div class="ece-row">${kpi(f3(r.before.ece), "calibration error before")}${kpi(f3(r.after.ece), "calibration error after", better ? "good" : "bad")}</div>
     <div class="helper">${r.note ? esc(r.note) : `Scored on the ${n0(r.scored_on)} texts you did not label, against ${esc(refLabel(S.reference))}.`}</div>
     <div style="margin-top:.5rem"><span class="formula">q = σ(${f2(r.map[0])} · logit p ${r.map[1] >= 0 ? "+" : "−"} ${f2(Math.abs(r.map[1]))})</span></div>`;
  const e = r.effect;
  const row = (l, bv, av) => `<tr><td>${l}</td><td class="num">${bv}</td><td class="num"><b>${av}</b></td></tr>`;
  $("#calib-effect").innerHTML = e ? `<h3 style="margin-top:1.25rem">Effect on “${esc($("#calib-query").selectedOptions[0].textContent)}”</h3>
    <div class="effect"><table class="cds--data-table cds--data-table--xs"><thead><tr>${th("")}${th("Before", "num")}${th("After", "num")}</tr></thead><tbody>
      ${row("answers", n0(e.before.answers), n0(e.after.answers))}
      ${e.before.errors != null ? row(`errors vs ${esc(refLabel(S.reference))}`, n0(e.before.errors), n0(e.after.errors)) : ""}
      ${row("expected errors", n1(e.before.expected_errors), n1(e.after.expected_errors))}
      ${row("model calls", n0(e.before.calls), n0(e.after.calls))}</tbody></table>
      <div class="moves">${e.n_entered ? `<p><b class="ok">Entered (${e.n_entered}):</b> ${e.entered.map((x) => esc(x.label) + (x.ref == null ? "" : x.ref ? " ✓" : " ✗")).join(", ")}</p>` : ""}
      ${e.n_left ? `<p><b class="bad">Left (${e.n_left}):</b> ${e.left.map((x) => esc(x.label) + (x.ref == null ? "" : x.ref ? " ✗" : " ✓")).join(", ")}</p>` : ""}</div></div>` : "";
  S.yours = true; S.labels = "yours"; fillTop(); status();
  return r;
}

// ------------------------------------------------------------------------------------------------ 3. who decides
const WHO_LABELS = [["data", "the data's own labels"], ["text", "what the text says"], ["lenient", "the text (ambiguous = yes)"],
  ["text_no_openai", "the text, without OpenAI's reader"], ["text_no_google", "the text, without Google's reader"]];
function fillWho() {
  fillSelect($("#who-labels"), WHO_LABELS.map(([v, l]) => ({ value: v, label: cap(l) })), S.who.labels);
  onWhoLabels(false);
  lastRanks = null;
  if (S.panel === "who") leaderboard();
  gameNext().catch(() => {});
}
function onWhoLabels(load = true) {
  S.who.labels = $("#who-labels").value;
  const refs = S.who.labels === "data" ? [["data", "the data's own labels"], ["text", "what the text says"]] : WHO_LABELS.filter(([v]) => v === S.who.labels);
  fillSelect($("#who-ref"), refs.map(([v, l]) => ({ value: v, label: cap(l) })), S.who.reference);
  S.who.reference = $("#who-ref").value;
  if (load) leaderboard();
}
export async function setWho(labels, reference) {
  $("#who-labels").value = labels; onWhoLabels(false);
  if (reference) { $("#who-ref").value = reference; S.who.reference = reference; }
  return leaderboard();
}
let lastRanks = null;
const famClass = (f) => f === "decision model" ? "dm" : f === "open LLM" ? "open" : f === "hosted LLM" ? "hosted" : "small";
const famColor = (f) => ({ dm: COLORS.blue, open: COLORS.orange, hosted: COLORS.hosted, small: COLORS.gray })[famClass(f)];
export async function leaderboard() {
  const r = await api("/api/leaderboard", { domain: S.domain, labels: S.who.labels, reference: S.who.reference });
  if (!r.rows.length) { $("#who-table").innerHTML = `<div class="empty" style="padding:1.5rem">${esc(cap(r.note))}.</div>`; $("#who-callout").innerHTML = ""; return r; }
  const base = r.ranks["data|data"] || {}, key = `${S.who.labels}|${S.who.reference}`;
  const max = Math.max(...r.rows.map((x) => x.hi || x.err)) * 1.05;
  const rows = r.rows.map((x) => {
    const b = base[x.decider], cur = r.ranks[key]?.[x.decider];
    const mv = b && cur && key !== "data|data" ? (cur < b ? `<span class="move up" title="up ${b - cur} from its rank against the data's own labels">${icon("arrow--up", 12)}${b - cur}</span>`
      : cur > b ? `<span class="move down" title="down ${cur - b} from its rank against the data's own labels">${icon("arrow--down", 12)}${cur - b}</span>` : `<span class="move muted">=</span>`) : "";
    return `<tr class="${x.family === "decision model" ? "dmrow" : ""}" data-decider="${esc(x.decider)}"><td class="num">${cur ?? `<span class="muted" title="trained on the same labels; shown for comparison, outside the ranking">–</span>`}</td><td>${mv}</td>
      <td class="name"><span class="fam ${famClass(x.family)}"></span>${esc(x.label)}${x.params ? ` <span class="muted">${esc(x.params)}</span>` : ""}</td>
      <td class="num"><b>${f3(x.err)}</b></td>
      <td><div class="errbar" title="${f3(x.lo)} to ${f3(x.hi)}"><span class="rng" style="left:${(100 * x.lo) / max}%;width:${(100 * (x.hi - x.lo)) / max}%"></span><span class="pt" style="left:${(100 * x.err) / max}%;background:${famColor(x.family)}"></span></div></td>
      <td class="num">${big(x.tokens_per_1k)}</td><td class="num">${x.usd_per_1k != null ? usd(x.usd_per_1k) : "–"}</td></tr>`;
  }).join("");
  $("#who-table").innerHTML = `<table class="cds--data-table cds--data-table--sm"><thead><tr>${th("Rank", "num")}${th("")}${th("Decider")}${th("Answer error", "num")}${th(`95% interval (${r.rows[0].draws} label draws)`)}${th("Tokens / 1K decisions", "num")}${th("$ / 1K", "num")}</tr></thead><tbody>${rows}</tbody></table>`;
  const n = r.engines, pp = r.ranks[key]?.["pplx-decider"], pb = base["pplx-decider"];
  const best = r.rows.find((x) => !x.family.startsWith("small"));
  $("#who-callout").innerHTML = `<div class="callout">${icon("scales", 20)}<div><p>Calibrated on 200 labels from <b>${esc(WHO_LABELS.find(([v]) => v === S.who.labels)[1])}</b> and scored against <b>${esc(r.reference_label)}</b>,
    pplx-decider ranks <b>${pp} of ${n}</b>${key !== "data|data" && pb ? ` (it ranks ${pb} against the data's own labels)` : ""}; the best decider is <b>${esc(best.label)}</b> (answer error ${f3(best.err)}).
    ${S.domain === "movies" ? "On Movies, the data's label is the critic's verdict, which a review snippet does not always show: the labels decide what “positive” means." : ""}</p>
    <div class="famkey"><span><span class="fam dm"></span>Decision models</span><span><span class="fam open"></span>Open LLMs</span><span><span class="fam hosted"></span>Hosted LLMs</span><span><span class="fam small"></span>Small models</span></div></div></div>`;
  $("#who-note").textContent = `Answer error over DecideBench's ${dom().label.toLowerCase()} queries: lower is better.`;
  lastRanks = r;
  S.who.last = r; S.who.rank = (name) => r.ranks[key]?.[name];
  return r;
}
export function focusDecider(name) {
  $$("#who-table tr").forEach((tr) => tr.classList.toggle("focus", tr.dataset.decider === name));
  const tr = $$("#who-table tr").find((x) => x.dataset.decider === name);
  if (tr) tr.scrollIntoView({ block: "center", behavior: "smooth" });
}
export async function gameNext(seed) {
  const g = await api("/api/game/next", { domain: S.domain, seed });
  S.who.game = g;
  $("#game-body").innerHTML = `<p class="helper" style="margin:0 0 .75rem">${n0(g.candidates)} decisions where the data's label and what the text says disagree, or the text is ambiguous. Read one and decide.</p>
    <div class="game-q">${esc(g.question)}</div><div class="game-text">${esc(g.text)}<div class="helper" style="margin-top:.5rem">${esc(g.ctx)}</div></div>
    <div class="game-btns"><button class="cds--btn cds--btn--secondary cds--btn--md" type="button" data-v="yes">Yes</button><button class="cds--btn cds--btn--secondary cds--btn--md" type="button" data-v="no">No</button><button class="cds--btn cds--btn--tertiary cds--btn--md" type="button" data-v="unsure">Can't tell</button></div><div id="game-reveal"></div>`;
  $$("#game-body .game-btns button").forEach((b) => (b.onclick = () => gameVote(b.dataset.v)));
  return g;
}
export async function gameVote(v, voter = "web") {
  const g = S.who.game;
  const r = await api("/api/game/vote", { domain: S.domain, pos: g.pos, atom: g.atom, vote: v, voter });
  const t = r.refs.text || {};
  const yn = (x) => (x == null ? "–" : x ? "yes" : "no");
  $("#game-body .game-btns").remove();
  $("#game-reveal").innerHTML = `<div class="reveal">
    <div class="r"><span>You</span><b>${esc(v === "unsure" ? "can't tell" : v)}</b></div>
    <div class="r"><span>The data's own label</span><b>${yn(r.refs.data)}</b></div>
    <div class="r"><span>Readers of the text</span><b style="color:var(--purple-70)">${esc((t.readers || []).join(" / "))}${t.adjudicator ? ` → ${esc(t.adjudicator)}` : ""}</b></div>
    ${t.reasons && t.reasons.length ? `<div class="why">“${esc(t.reasons[0].replace(/^"|"$/g, ""))}”</div>` : ""}
    <div class="r"><span>pplx-decider</span><b>p ${f2(r.pplx.p)}${r.pplx.q != null ? ` · calibrated ${f2(r.pplx.q)}` : ""}</b></div>
    ${r.refs["gpt-4.1"] ? `<div class="r"><span>GPT-4.1</span><b>${esc(r.refs["gpt-4.1"])}</b></div>` : ""}
    </div><div class="tally">${kpi(n0(r.tally.with_text), "sided with the text")}${kpi(n0(r.tally.with_data), "sided with the data")}${kpi(n0(r.tally.cant_tell), "could not tell")}</div>
    <div style="margin-top:.75rem;display:flex;gap:1rem;align-items:center"><button id="game-next" class="cds--btn cds--btn--primary cds--btn--md" type="button">Next text${icon("arrow--right", 16, "cds--btn__icon")}</button>
    <a class="cds--link" href="/tally" target="_blank">Tally for a second screen ${icon("launch", 16)}</a></div>`;
  $("#game-next").onclick = () => gameNext();
  return r;
}

// ------------------------------------------------------------------------------------------------ 4. plan
function fillPlan() {
  const qs = dom().plan_queries;
  fillSelect($("#plan-query"), qs.map((q) => ({ value: q.qid, label: `${q.description} (${q.answers} answers, ${q.decisions.toLocaleString()} decisions)` })),
    (qs.find((q) => /towed/.test(q.description)) || qs[0] || {}).qid);
  $("#plan-next").innerHTML = `<div class="empty" style="padding:1.5rem 1rem">${icon("tag", 32, "big-ico")}<h4>Spend labels where they change the answer</h4>
    Pick a query and a budget, and press <b>Plan labels</b>. The planner then shows the decision whose label most reduces the answer's expected error;
    label it yourself, or let the reference's label stand. The chart compares the planner with labeling the decisions closest to 0.5.</div>`;
  $("#plan-uncertain").classList.add("hidden");
  $("#plan-chart").innerHTML = `<div class="empty">The curves appear after you plan.</div>`; $("#plan-summary").innerHTML = "";
}
export async function planStart(qid, budget) {
  if (qid) $("#plan-query").value = qid;
  if (budget) $("#plan-budget").value = budget;
  const btn = $("#plan-start");
  busy(btn, true, "Planning");
  try {
    const r = await api("/api/plan/start", { domain: S.domain, decider: S.decider, labels: S.labels, reference: S.reference,
      qid: $("#plan-query").value, budget: Math.max(5, Math.min(200, +$("#plan-budget").value || 40)) });
    S.plan.session = r.session; S.plan.view = r; renderPlan(); return r;
  } finally { busy(btn, false); }
}
export async function planLabel(label, auto = 0) {
  const r = await api("/api/plan/label", { session: S.plan.session, label, auto });
  S.plan.view = r; renderPlan(); return r;
}
function renderPlan() {
  const v = S.plan.view, n = v.next;
  $("#plan-next").innerHTML = n ? `<h3>Label next: decision ${v.now.labels + 1} · expected error reduction ${f2(n.gain)}</h3>
      <div class="tags">${tag(esc(n.atom), "cool-gray")}${tag(`calibrated ${f2(n.q)}`, "blue")}${tag(esc(n.ctx), "gray")}${tag(`affects: ${esc(n.answer)}`, "outline")}</div>
      <div class="helper" style="margin-top:.5rem">${esc(n.question)}</div><div class="next-text">${esc(n.text)}</div>
      <div class="plan-actions"><button class="cds--btn cds--btn--secondary cds--btn--md" type="button" id="pl-yes">Yes</button><button class="cds--btn cds--btn--secondary cds--btn--md" type="button" id="pl-no">No</button>
      <span class="helper refsays">${esc(cap(v.reference))} says <b>${n.ref ? "yes" : "no"}</b></span>
      <button class="cds--btn cds--btn--ghost cds--btn--md" type="button" id="pl-auto">Label the next 10 with the reference${icon("skip--forward", 16, "cds--btn__icon")}</button></div>`
    : `<div class="empty">Every decision in this query is labeled.</div>`;
  if (n) { $("#pl-yes").onclick = () => planLabel(1); $("#pl-no").onclick = () => planLabel(0); $("#pl-auto").onclick = () => planLabel(null, 10); }
  $("#plan-uncertain").classList.remove("hidden");
  $("#plan-uncertain").innerHTML = `<h3>Least certain answers of “${esc(v.query)}” (${esc(v.decider)})</h3><table class="cds--data-table cds--data-table--xs"><thead><tr>${th("Answer")}${th("P(answer)")}${th(esc(cap(v.reference)))}</tr></thead><tbody>
    ${v.uncertain.map((a) => `<tr><td>${esc(a.label)}</td><td><div class="pcell"><div class="pbar ${a.P > 0.5 ? "" : "out"}"><i style="width:${100 * a.P}%"></i><span class="t" style="left:50%"></span></div><b>${f2(a.P)}</b></div></td><td>${a.truth == null ? tag("unknown", "gray") : a.truth ? tag("in", "green") : tag("out", "gray")}</td></tr>`).join("")}</tbody></table>`;
  const C = v.curves, U = v.user;
  const yMax = Math.max(...C.planner.map((p) => p.actual), ...C.band.map((p) => p.actual), ...U.map((p) => p.actual), 1) * 1.1;
  $("#plan-chart").innerHTML = lineChart({ width: 460, height: 290, xMax: v.budget, yMax, xLabel: "labels", yLabel: "answer errors",
    series: [{ name: "band (closest to 0.5)", color: COLORS.gray, dash: "6 4", points: C.band.map((p) => [p.labels, p.actual]) },
      { name: "planner", color: COLORS.blue, points: C.planner.map((p) => [p.labels, p.actual]) },
      { name: "planner, expected", color: COLORS.blue, width: 1, opacity: 0.55, points: C.planner.map((p) => [p.labels, p.expected]) },
      { name: "your labels", color: COLORS.magenta, points: U.map((p) => [p.labels, p.actual]), dots: 4 }] }) +
    legend([[COLORS.blue, "query-aware planner"], [COLORS.gray, "band (closest to 0.5)", "dash"], [COLORS.magenta, "your labels", "dot"]]) +
    `<div class="helper">Thick: errors against ${esc(v.reference)} · thin: the planner's expected errors.</div>`;
  const last = (a) => a[a.length - 1];
  $("#plan-summary").innerHTML = `<div class="tally two">${kpi(n0(C.planner[0].actual), "errors with no labels")}${kpi(n0(last(C.planner).actual), `planner after ${last(C.planner).labels} labels`, "good")}
    ${kpi(n0(last(C.band).actual), `band after ${last(C.band).labels} labels`)}${kpi(U.length > 1 ? n0(last(U).actual) : "–", U.length > 1 ? `you, after ${last(U).labels} labels` : "you: label above")}</div>
    <p class="helper" style="margin-top:.75rem">${n0(v.answers_total)} candidate answers rest on ${n0(v.decisions)} decisions.${v.evaluated < v.answers_total ? ` Errors count the ${n0(v.evaluated)} answers the reference labels completely.` : ""}${v.missing ? ` ${n0(v.missing)} decisions are missing and start at 0.5.` : ""}</p>`;
}

// ------------------------------------------------------------------------------------------------ chrome
// below desktop width the panels stack and the page scrolls (app.css)
const stacked = () => matchMedia("(max-width: 1055px)").matches;

export function show(panel) {
  const changed = S.panel !== panel;
  S.panel = panel;
  $$("#nav a").forEach((a) => { const on = a.dataset.panel === panel; a.classList.toggle("cds--header__menu-item--current", on); on ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"); });
  $$(".panel").forEach((p) => p.classList.toggle("active", p.id === `panel-${panel}`));
  if (stacked()) {
    const tab = $(`#nav a[data-panel="${panel}"]`), bar = tab.closest("nav");
    bar.scrollTo({ left: tab.offsetLeft - (bar.clientWidth - tab.offsetWidth) / 2, behavior: "smooth" });
    if (changed) window.scrollTo({ top: 0 });
  }
  if (panel === "who" && !lastRanks) leaderboard();
  if (panel === "calib") fillCalib();
  if (!new URLSearchParams(location.search).get("tour")) history.replaceState(null, "", `#${panel}`);
}
function status() {
  const m = deciderMeta(S.decider);
  const live = S.meta.live[baseDecider()] ? (S.health[baseDecider()]?.ok ? "live and recorded" : "recorded; live endpoint offline") : "recorded";
  $("#status").innerHTML = `<span>Decider <b>${esc(m.label)}</b> (${live})</span><span class="sep"></span>
    <span>Calibration <b>${esc($("#labels").selectedOptions[0]?.textContent || S.labels)}</b></span><span class="sep"></span>
    <span>Reference <b>${esc(cap(refLabel(S.reference)))}</b></span><span class="sep"></span>
    <span>Model calls: last query <b>${n0(S.session.lastCalls ?? 0)}</b> · session <b>${n0(S.session.calls)}</b></span><span class="sep"></span>
    <span>Query time <b>${S.session.ms != null ? n0(S.session.ms) + " ms" : "–"}</b></span>
    <span class="right">DecideSQL ${esc(S.meta.version)}</span>`;
}
export async function liveStatus() {
  const names = Object.keys(S.meta.live);
  if (!names.length) { S.health = {}; setLive([], []); return; }
  try { S.health = await api("/api/health", undefined, { notify: false }); } catch (e) { S.health = {}; }
  setLive(names, names.filter((n) => S.health[n]?.ok));
}
function setLive(names, online) {
  const dot = $("#live-btn .live-dot");
  dot.className = `live-dot ${online.length ? "ok" : "down"}`;
  $("#live-label").textContent = !names.length ? "Recorded decisions only" : online.length === 1 && names.length === 1 ? `${online[0]} online`
    : online.length ? `${online.length} of ${names.length} live deciders online` : names.length === 1 ? `${names[0]} offline` : "Live deciders offline";
  if ($("#modal").classList.contains("is-visible") && $("#modal-label").textContent === "Live deciders") liveModal();
  status();
}
function liveModal() {
  const names = Object.keys(S.meta.live);
  const rows = names.map((n) => { const h = S.health[n] || {}; return `<div class="r"><span class="live-dot ${h.ok ? "ok" : "down"}"></span>
    <div><b>${esc(n)}</b> <span class="helper">${esc(S.meta.live[n].url)}</span>${!h.ok && S.meta.live[n].laptop ? `<div class="helper">Start it in a second terminal (the first start downloads its model, 1.7 GB):</div>${cmd("decide-sql serve")}` : ""}</div>
    ${h.ok ? tag("online", "green") : tag("offline", "gray")}</div>`; }).join("");
  openModal("Live deciders", names.length ? "Who decides what is not recorded" : "No live decider configured",
    `<p>Recorded decisions answer every example query, offline. A predicate of your own needs a <b>live decider</b>: a decision model on a GPU server, or the laptop decider (a zero-shot NLI model that runs on this machine).</p>
     ${names.length ? `<div class="live-list">${rows}</div>` : `<p>Start the demo with <code>--live</code> to run the laptop decider with it:</p>${cmd("decide-sql demo --live")}`}
     <p class="helper">Configured from ${esc(S.meta.configs.map((c) => c.split("/").pop()).join(", ") || "nothing")}. Other servers: <code>decide-sql demo --config local,my-server.toml</code> (see docs/deciders.md).</p>`);
}
function helpModal() {
  const un = S.meta.unavailable;
  openModal("Help", "How to use this demo", `<div class="help-grid">
    <div><h4>1 · Ask</h4><p>Pick an example, press <b>Explain</b> to see the decisions it needs, then <b>Run query</b>. Click an answer to see the texts behind it.</p></div>
    <div><h4>2 · Your own predicate</h4><p>Type any phrase into <code>decide(text, '…')</code> and run it on a live decider; then label 20 texts to calibrate it.</p></div>
    <div><h4>3 · Who decides?</h4><p>Decision models and LLMs ranked on DecideBench under different calibration labels and references, and a vote on disputed texts.</p></div>
    <div><h4>4 · Label where it matters</h4><p>The label planner: which decision to label next so that the answer improves fastest.</p></div></div>
    <h4 style="margin:1.25rem 0 .25rem">The bar at the top</h4><p class="muted">The <b>dataset</b>, the <b>decider</b> that answers predicates (recorded decisions of 18 deciders, or a live one), the <b>labels</b> its probabilities are calibrated on, and the <b>reference</b> that answers are scored against.</p>
    ${un.length ? `<h4 style="margin:1.25rem 0 .25rem">More datasets</h4><p class="muted">${un.map((u) => esc(u.label)).join(" and ")} cannot be redistributed; download and build ${un.length > 1 ? "them" : "it"} from the source (a minute each), then restart the demo:</p>${cmd(un.length > 1 ? "decide-sql data fetch all" : un[0].fetch)}` : ""}
    <h4 style="margin:1.25rem 0 .25rem">More</h4><p class="muted"><a class="cds--link" href="/?tour=main">Guided tour</a> plays every view with captions · <a class="cds--link" href="/vote" target="_blank">/vote</a> asks the same question on a phone · <a class="cds--link" href="/tally" target="_blank">/tally</a> shows the votes and a QR code. Shortcut: <kbd>${isMac ? "⌘" : "Ctrl"}</kbd> <kbd>Enter</kbd> runs the query.</p>`);
}
const isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);

async function init() {
  const P = new URLSearchParams(location.search);
  $$("[data-icon]").forEach((el) => { el.outerHTML = icon(el.dataset.icon, +(el.dataset.size || 16), el.dataset.class || ""); });
  $("#kbd-mod").textContent = isMac ? "⌘" : "Ctrl";
  try { S.meta = await api("/api/meta"); } catch (e) {
    document.querySelector(".workspace").innerHTML = notice("error", "Cannot reach the DecideSQL server", "Start it with <code>decide-sql demo</code> and reload this page.", false);
    return;
  }
  if (!S.meta.domains[S.domain]) S.domain = Object.keys(S.meta.domains)[0];
  onDomain();
  $("#domain").onchange = (e) => { S.domain = e.target.value; onDomain(); status(); };
  $("#decider").onchange = (e) => { S.decider = e.target.value; status(); if (S.ask.result) runQuery({ quiet: true }); };
  $("#labels").onchange = (e) => { S.labels = e.target.value; status(); if (S.ask.result) ask().catch(() => {}); };
  $("#reference").onchange = (e) => { S.reference = e.target.value; status(); if (S.ask.result) ask().catch(() => {}); };
  $("#example").onchange = (e) => { setSQL(dom().examples[+e.target.value].sql); S.ask.prev = null; $("#ask-notice").innerHTML = ""; };
  $("#sql").oninput = renderHL;
  $("#sql").onkeydown = (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); runQuery(); } };
  $("#explain").onclick = async () => { const b = $("#explain"); busy(b, true, "Explaining"); $("#ask-notice").innerHTML = ""; try { await explain(); } catch (e) { /* shown */ } finally { busy(b, false); } };
  $("#run").onclick = () => runQuery();
  $("#calib-atom").onchange = onCalibAtom;
  $("#calib-draw").onclick = () => calibDraw();
  $("#calib-fit").onclick = () => calibFit();
  $("#calib-live").onclick = () => { const ex = dom().examples.findIndex((e) => e.live); show("ask"); if (ex >= 0) { $("#example").value = String(ex); setSQL(dom().examples[ex].sql); } $("#sql").focus(); };
  $("#who-labels").onchange = () => onWhoLabels();
  $("#who-ref").onchange = () => { S.who.reference = $("#who-ref").value; leaderboard(); };
  $("#plan-start").onclick = () => planStart();
  $$("#nav a").forEach((a) => { a.onclick = () => show(a.dataset.panel); a.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); show(a.dataset.panel); } }; });
  $("#live-btn").onclick = liveModal;
  $("#help-btn").onclick = helpModal;
  $("#tour-btn").onclick = () => { location.href = "/?tour=main"; };
  $("#modal-close").onclick = closeModal; $("#modal-ok").onclick = closeModal;
  $("#modal").onclick = (e) => { if (e.target.id === "modal") closeModal(); };
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });
  document.addEventListener("click", (e) => {
    const c = e.target.closest("[data-copy]");
    if (c) { navigator.clipboard?.writeText(c.dataset.copy); toast(c.dataset.copy, { kind: "success", title: "Copied" }); }
    const u = e.target.closest("[data-use-decider]");
    if (u) { setTop({ decider: u.dataset.useDecider }); runQuery(); }
    const x = e.target.closest("[data-close]");
    if (x) x.closest(".cds--inline-notification")?.remove();
  });
  window.addEventListener("resize", fitEditor);
  status();
  liveStatus();
  setInterval(liveStatus, 10000);
  window.DecideSQL = { S, api, setTop, setSQL, explain, explainOpen, runQuery, ask, showLineage, show, calibDraw, calibFit, calibLabel,
    setWho, leaderboard, focusDecider, gameNext, gameVote, planStart, planLabel, liveStatus, $, $$ };
  if (P.get("tour")) { const { runTour } = await import("/static/tour.js"); runTour(P.get("tour"), P); return; }
  const h = location.hash.slice(1);
  if (["ask", "calib", "who", "plan"].includes(h)) show(h);
  document.title = "DecideSQL";
}
init();
