// Copyright IBM Corp. 2026
// SPDX-License-Identifier: Apache-2.0

// The guided tour: plays each view of the interface with a caption (the Tour button, or /?tour=main).
//   ?tour=main               play it; each step runs for its `secs`
//   ?tour=main&live=<name>   the live decider of the "your own predicate" step (default pplx-flash, else nli-deberta)

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function spot(sel) {
  document.querySelectorAll(".spot").forEach((e) => e.classList.remove("spot"));
  if (!sel) return;
  const els = [...document.querySelectorAll(sel)];
  els.forEach((e) => e.classList.add("spot"));
  // below desktop width the panels stack and the page scrolls (app.css): bring the first spotlit element into view
  if (els.length && matchMedia("(max-width: 1055px)").matches) els[0].scrollIntoView({ block: "center", behavior: "smooth" });
}

async function typeInto(D, before, phrase, after, ms = 45) {
  for (let i = 0; i <= phrase.length; i++) { D.setSQL(before + phrase.slice(0, i) + after); await sleep(ms); }
}

async function slide(D, to, steps = 8, ms = 120) {
  const from = D.S.ask.threshold;
  for (let k = 1; k <= steps; k++) {
    D.S.ask.threshold = Math.round((from + ((to - from) * k) / steps) * 20) / 20;
    await D.ask();
    await sleep(ms);
  }
}

function rowKey(D, text) { const r = D.S.ask.result.rows.find((x) => x.cells.some((c) => String(c).includes(text))); return r && r.key; }

export const TOURS = {
  main: [
    {
      id: "intro", caption: "DecideSQL: semantic SQL that knows how sure it is",
      secs: 8,
      act: async (D) => { D.show("ask"); D.setTop({ domain: "vehicles", decider: "pplx-decider", labels: "data", reference: "data" }); D.$("#example").value = "0"; D.setSQL(D.S.meta.domains.vehicles.examples[0].sql); spot(".editor"); },
    },
    {
      id: "explain", caption: "Explain: the decisions a query needs, and what they cost on each decider",
      secs: 12,
      act: async (D) => { D.explainOpen(false); await D.explain(); spot("#explain-card"); await sleep(5500); D.explainOpen(true); spot("#explain-card"); },
    },
    {
      id: "run", caption: "Every answer carries its probability: p_any and p_none are ordinary SQL aggregates",
      secs: 10,
      act: async (D) => { D.explainOpen(false); await D.runQuery({ quiet: true }); spot("#ask-summary .chips"); },
    },
    {
      id: "threshold", caption: "Move the threshold: expected precision and the recall estimate (solid) against the actual ones (dashed)",
      secs: 8,
      act: async (D) => { spot(".thresh"); await slide(D, 0.85, 7, 220); await sleep(800); await slide(D, 0.5, 7, 160); },
    },
    {
      id: "lineage", caption: "Why is it an answer? The decisions behind it, with what every reference says",
      secs: 12,
      act: async (D) => { spot(null); await D.showLineage(rowKey(D, "TERRAIN 2023")); await sleep(600); spot("#lineage .dec.hot, #ask-table tr.sel"); },
    },
    {
      id: "reference", caption: "Score against what the text says: the same answers, a different verdict",
      secs: 8,
      act: async (D) => { D.setTop({ reference: "text" }); await D.ask(); spot("#ask-summary .chips"); },
    },
    {
      id: "live", needs: "live", caption: "Your own predicate, decided live",
      secs: 12,
      act: async (D, P) => {
        spot(null);
        D.setTop({ reference: "data" });
        const ex = D.S.meta.domains.vehicles.examples.findIndex((e) => e.live);
        D.$("#example").value = String(ex);
        const sql = D.S.meta.domains.vehicles.examples[ex].sql, phrase = "the driver lost power steering";
        const live = pickLive(D, P);
        await D.api("/api/forget", { domain: "vehicles", decider: live, alias: phrase });
        D.setTop({ decider: live, labels: "none" });
        const [before, after] = sql.split(phrase);
        spot(".editor");
        await typeInto(D, before, phrase, after, 40);
        await sleep(400);
        spot("#progress, #explain-card");
        await D.runQuery();
        spot("#ask-table");
      },
    },
    {
      id: "rerun", needs: "live", caption: "Run it again: no model calls. A stored decision is not asked again",
      secs: 8,
      act: async (D) => { await D.runQuery({ quiet: true }); spot("#ask-summary .chips, #status"); await sleep(2500); await D.showLineage(D.S.ask.result.rows[0].key); },
    },
    {
      id: "calibrate", needs: "movies", caption: "Calibrate with a few labels: answers change with no model call",
      secs: 12,
      act: async (D) => {
        spot(null);
        D.setTop({ domain: "movies", decider: "elephant-1", labels: "none", reference: "data" });
        D.show("calib");
        D.$("#calib-atom").value = "positive"; D.$("#calib-atom").onchange();
        await D.calibDraw(1); spot("#calib-items");
        await sleep(5000);
        await D.calibFit(); spot("#calib-rel svg, #calib-effect");
      },
    },
    {
      id: "drawagain", needs: "movies", caption: "Twenty labels vary: draw again",
      secs: 8,
      act: async (D) => { D.setTop({ labels: "none" }); await D.calibDraw(7); await sleep(1500); await D.calibFit(); spot("#calib-rel svg"); },
    },
    {
      id: "who", needs: "movies", caption: "Who decides? Fifteen deciders on DecideBench's movie queries",
      secs: 10,
      act: async (D) => { spot(null); D.setTop({ decider: "pplx-decider", labels: "data", reference: "data" }); D.show("who"); await D.setWho("data", "data"); D.focusDecider("pplx-decider"); spot("#who-callout"); },
    },
    {
      id: "who-text", needs: "movies", caption: "Same answers, scored against what the text says",
      secs: 8,
      act: async (D) => { await D.setWho("data", "text"); await sleep(300); D.focusDecider("pplx-decider"); spot("#who-callout"); },
    },
    {
      id: "who-textlabels", needs: "movies", caption: "Calibrate on texts read: the labels decide what “positive” means",
      secs: 8,
      act: async (D) => { await D.setWho("text", "text"); await sleep(300); D.focusDecider("pplx-decider"); spot("#who-callout"); },
    },
    {
      id: "who-vehicles", caption: "On vehicle complaints, pplx-decider ranks first under every strict reference",
      secs: 8,
      act: async (D) => { D.setTop({ domain: "vehicles", decider: "pplx-decider", labels: "data", reference: "data" }); D.show("who"); await D.setWho("text", "text"); D.focusDecider("pplx-decider"); spot("#who-callout"); },
    },
    {
      id: "game", caption: "Who is right? Read a disputed text and vote, here or on a phone",
      secs: 10,
      act: async (D) => { spot("#game"); await D.gameNext(3); await sleep(4500); await D.gameVote("yes", "tour"); },
    },
    {
      id: "plan", caption: "Label where it matters: the planner against a confidence band",
      secs: 14,
      act: async (D) => {
        spot(null); D.setTop({ domain: "vehicles", decider: "pplx-decider", labels: "data", reference: "data" }); D.show("plan");
        const q = D.S.meta.domains.vehicles.plan_queries.find((x) => /towed/.test(x.description)).qid;
        await D.planStart(q, 40); spot("#plan-next"); await sleep(5000);
        for (let k = 0; k < 4; k++) { await D.planLabel(null, 3); await sleep(1200); }
        spot("#plan-chart, #plan-summary");
      },
    },
    {
      id: "close", caption: "github.com/decidesql/decide-sql · make live",
      secs: 8,
      act: async (D) => { spot(null); D.setTop({ domain: "vehicles", decider: "pplx-decider", labels: "data", reference: "data" }); D.show("ask"); D.$("#example").value = "0"; D.setSQL(D.S.meta.domains.vehicles.examples[0].sql); await D.runQuery({ quiet: true }); },
    },
  ],
};

function pickLive(D, P) {
  const want = P.get("live") || "pplx-flash";
  const live = D.S.meta.live, up = (n) => live[n] && D.S.health?.[n]?.ok;
  if (up(want)) return want;
  if (up("nli-deberta")) return "nli-deberta";
  return Object.keys(live).find(up);
}

// why a step cannot run here (a dataset that is not downloaded, no live decider online), or null
function missing(D, P, st) {
  if (st.needs === "movies" && !D.S.meta.domains.movies) return "this step needs the Movies dataset: decide-sql data fetch movies";
  if (st.needs === "live" && !pickLive(D, P)) return "this step needs a live decider: decide-sql demo --live";
  return null;
}

export async function runTour(name, P) {
  const D = window.DecideSQL, steps = TOURS[name];
  const cap = document.getElementById("caption");
  D.S.health = await D.api("/api/health").catch(() => ({}));
  for (let i = 0; i < steps.length; i++) {
    const st = steps[i];
    const t0 = performance.now();
    cap.classList.remove("hidden");
    cap.querySelector(".caption-step").textContent = `${i + 1} / ${steps.length}`;
    cap.querySelector(".caption-text").textContent = st.caption;
    const why = missing(D, P, st);
    if (why) {
      console.info(`tour step ${st.id} skipped: ${why}`);
      cap.querySelector(".caption-text").textContent = `${st.caption} (skipped: ${why})`;
      await sleep(2500);
      continue;
    }
    try { await st.act(D, P); } catch (e) { console.error(`tour step ${st.id}:`, e); }
    const left = st.secs * 1000 + 600 - (performance.now() - t0);
    if (left > 0) await sleep(left);
  }
  await sleep(1500);
  cap.classList.add("hidden");
  spot(null);
}
