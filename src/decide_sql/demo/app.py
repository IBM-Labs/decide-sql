# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""The demo's application state and its operations, one group per view:

    1. Ask        SQL with decide(); Explain (the decisions a query needs and what they would cost on each decider);
                  answers with probabilities, expected precision and recall at a threshold, errors against a chosen
                  reference; the lineage of an answer with every reference side by side
    2. Live       a predicate in your own words, decided live (a laptop decider or a GPU server), then free on rerun
       Calibrate  label a few texts drawn across the probability range, fit a Platt map, see answers change at no cost
    3. Who decides  the DecideBench leaderboard under a choice of calibration labels and reference, and the
                  "who is right?" vote on decisions where the references disagree
    4. Plan       the label planner: which decision to label next so that the answer improves fastest

Recorded decisions come from the bundle; live ones from the endpoints of the decider configuration. References (the
data's own labels, the text reference and its variants, an LLM's answers) are stores too, so the same SQL computes the
reference answer of any query.
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid

import duckdb
import numpy as np
import pandas as pd

from .. import bundle, datasets
from ..calibration import apply_map, platt, reliability, stratified_sample
from ..deciders import Registry
from ..engine import DecideSQL, as_question, store_for
from ..lineage import Compiled, gains
from ..util import clean, h, home_dir, jsonable
from .domains import CONFIG, LABELS, REFERENCE_HELP, REFERENCES

ATOM_RE = re.compile(r"decide(?:_raw)?\(\s*[\w.]+\s*,\s*'([^']+)'")
BAND = (0.2, 0.8)
SHOWN = ["pplx-decider", "pplx-flash", "elephant-1", "nli-deberta", "llama-3.1-405b-token", "mistral-large-3-token",
         "gpt-oss-120b", "llama-4-maverick", "gpt-4.1", "gpt-4.1-token", "gemini-2.5-flash", "gemini-2.5-flash-token"]
CASCADES = ["cascade:pplx-decider>gpt-4.1@0.2-0.8", "cascade:pplx-decider>llama-3.1-405b-token@0.2-0.8"]
LLM_REFS = ["gpt-4.1", "llama-3.1-405b-token"]
CONFIG_OF = {("data", "data"): ("gold", "gold"), ("data", "text"): ("gold", "text"), ("text", "text"): ("text", "text"),
             ("lenient", "lenient"): ("lenient", "lenient"), ("text_no_openai", "text_no_openai"):
             ("lfo_openai", "lfo_openai"), ("text_no_google", "text_no_google"): ("lfo_google", "lfo_google")}


def decider_label(name: str) -> str:
    meta = bundle.deciders()
    if name.startswith("cascade:"):
        dm, rest = name[8:].split(">")
        llm, band = rest.split("@")
        lo, hi = band.split("-")
        return f"{meta.get(dm, {}).get('label', dm)} → {meta.get(llm, {}).get('label', llm)} on [{lo}, {hi}]"
    if name.startswith("llm-ref:"):
        return f"{meta.get(name[8:], {}).get('label', name[8:])}'s answers"
    return meta.get(name, {}).get("label", name)


class Domain:
    def __init__(self, key: str, app: App):
        self.key, self.app, self.cfg = key, app, CONFIG[key]
        it = bundle.items(key)
        self.items = it
        self.ids = it.item_id.values
        self.pos = pd.Series(np.arange(len(it)), index=self.ids)
        self.text = dict(zip(it.item_id.values, it.text.values))
        self.ih_pos = dict(zip(it.ih.values, np.arange(len(it))))
        con = duckdb.connect(str(datasets.ensure(key)), read_only=True)
        c = con.execute(self.cfg["ctx"]).df()
        self.ctx = dict(zip(c.item_id.astype(np.int64), c.ctx.astype(str)))
        self.answer_labels = {}
        for sql in self.cfg["answer_label"].values():
            d = con.execute(sql).df()
            self.answer_labels.update(dict(zip(d.k.astype(str), d.label.astype(str))))
        con.close()
        self.questions = bundle.questions()[key]
        self.data = bundle.data_labels(key)
        self.atoms = [a for a in self.questions if a in self.data]
        self.bench_atoms = {"vehicles": ["fire", "crash", "injury", "towed"], "movies": ["positive"],
                            "products": ["positive", "negative"]}[key]
        recorded = set(bundle.decisions(key).decider.unique())
        self.deciders = [d for d in SHOWN if d in recorded or app.registry.get(d)] + \
                        [d for d in sorted(recorded) if d not in SHOWN]
        self.deciders += [c for c in CASCADES if c.split(">")[1].split("@")[0] in recorded]
        self.refs = {}
        for r in REFERENCES:
            vals = {a: bundle.reference_values(key, r, a) for a in self.atoms}
            vals = {a: v for a, v in vals.items() if v is not None}
            if vals:
                self.refs[r] = vals
        for llm in LLM_REFS:
            rec = bundle.recorded(key, llm)
            if rec:
                self.refs[f"llm-ref:{llm}"] = {a: np.where(ans == 1, 1.0, np.where(ans == 0, 0.0, np.nan))
                                              for a, (_, ans) in rec.items()}
        for r, vals in self.refs.items():
            self._fill(f"ref:{key}:{r}", vals)
        self.maps: dict[tuple, tuple] = {}      # (decider, question, source) -> (a, b)
        self.engines: dict[str, DecideSQL] = {}
        self.lock = threading.RLock()
        self._compiled = None
        self.tref = bundle.text_reference(key).set_index(["pos", "atom"]).sort_index()

    # ------------------------------------------------------------------ stores and engines
    def _fill(self, name: str, vals: dict) -> None:
        st = store_for(name, None)
        ihs = self.items.ih.values
        for a, v in vals.items():
            ok = ~np.isnan(v)
            q = self.questions[a]
            st.data.setdefault(h(q), {}).update(zip(ihs[ok], v[ok].astype(float)))
            st.questions[h(q)] = q

    def engine(self, name: str) -> DecideSQL:
        with self.lock:
            if name not in self.engines:
                live = not (name.startswith("ref:") or name.startswith("cascade:"))
                self.engines[name] = DecideSQL(self.key, decider=name, registry=self.app.registry, live=live, maps={},
                                               external_access=False)
            return self.engines[name]

    def ref_engine(self, ref: str) -> DecideSQL:
        return self.engine(f"ref:{self.key}:{ref}")

    # ------------------------------------------------------------------ probabilities and maps
    def raw(self, decider: str, atom: str) -> np.ndarray:
        """Recorded or live P(yes) of a decider for every item (NaN where it has no decision)."""
        name = decider.split(">")[0][8:] if decider.startswith("cascade:") else decider
        q = self.question(atom)
        known = store_for(name, self.key).get(q)
        return np.array([known.get(i, np.nan) for i in self.items.ih.values], float)

    def question(self, alias: str) -> str:
        return self.questions.get(alias) or as_question(alias)

    def default_map(self, decider: str, atom: str, source: str, seed: int = 17):
        """The default map: a Platt map from 200 labels drawn in five strata of the decider's probability."""
        key = (decider, self.question(atom), source)
        if key in self.maps:
            return self.maps[key]
        if source not in ("data", "text") or atom not in self.refs.get(source, {}):
            return None
        p = self.raw(decider, atom)
        y = self.refs[source][atom]
        ok = np.flatnonzero(~np.isnan(p) & ~np.isnan(y))
        if len(ok) < 50:
            return None
        idx, w = stratified_sample(p[ok], 200, np.random.default_rng(seed))
        try:
            m = platt(p[ok][idx], y[ok][idx], w)
        except ValueError:
            m = None
        self.maps[key] = m
        return m

    def set_maps(self, eng: DecideSQL, decider: str, labels: str, aliases: list[str]) -> None:
        eng.maps.clear()
        if labels == "none":
            return
        base = decider.split(">")[0][8:] if decider.startswith("cascade:") else decider
        for a in aliases:
            q = self.question(a)
            m = self.maps.get((base, q, "yours")) if labels == "yours" else None
            if m is None and labels in ("data", "text", "yours"):
                m = self.default_map(base, a, "data" if labels == "yours" else labels) if a in self.questions else None
            if m is not None:
                eng.maps[q] = m

    def compiled(self) -> list[Compiled]:
        with self.lock:
            if self._compiled is None:
                con = duckdb.connect(str(datasets.ensure(self.key)), read_only=True)
                self._compiled = [Compiled(x, con.execute(x.lineage_sql()).df(), self.pos)
                                  for x in bundle.instances(self.key)]
                con.close()
            return self._compiled

    def answer_label(self, k: str) -> str:
        if k in self.answer_labels:
            return self.answer_labels[k]
        try:
            i = int(k)
            if i in self.text:
                t = clean(self.text[i])
                return f"#{i}: " + (t[:60] + "…" if len(t) > 60 else t)
        except ValueError:
            pass
        return k


class App:
    def __init__(self, domains: list[str] | None = None, configs: list[str] | None = None, log=print):
        self.registry = Registry.load(configs)
        self.domains: dict[str, Domain] = {}
        self.skipped: dict[str, str] = {}
        for k in domains or bundle.DOMAINS:
            t0 = time.time()
            try:
                self.domains[k] = Domain(k, self)
                log(f"  {k:9s} {len(self.domains[k].items):6,} texts, {len(self.domains[k].deciders)} deciders "
                    f"({time.time() - t0:.1f}s)")
            except FileNotFoundError:
                self.skipped[k] = f"decide-sql data fetch {k}"
                log(f"  {k:9s} not downloaded: decide-sql data fetch {k}")
        if not self.domains:
            raise FileNotFoundError("no dataset could be loaded")
        self.jobs: dict[str, dict] = {}
        self.plans: dict[str, Plan] = {}
        self.votes_path = home_dir() / "votes.jsonl"
        self.health_cache: dict = {}
        self.health_at = 0.0
        self.vote_url: str | None = None        # set by the server when other devices can reach it

    def close(self) -> None:
        """Store the live decisions and close every engine's connection (on shutdown)."""
        for d in self.domains.values():
            with d.lock:
                engines, d.engines = list(d.engines.values()), {}
            for e in engines:
                try:
                    e.close()
                except Exception:           # noqa: BLE001  (closing anyway)
                    pass

    # ================================================================== meta
    def meta(self) -> dict:
        from .. import __version__
        dm = bundle.deciders()
        man = bundle.manifest()["domains"]
        out = {"version": __version__, "domains": {}, "references": REFERENCES, "labels": LABELS,
               "unavailable": [{"key": k, "label": CONFIG[k]["label"], "about": CONFIG[k]["about"],
                                "fetch": f"decide-sql data fetch {k}", "items": man[k]["items"]}
                               for k in bundle.DOMAINS if k not in self.domains and not datasets.available(k)],
               "live": {n: {"url": b.url, "model": b.model, "laptop": n == "nli-deberta"}
                        for n, b in self.registry.backends.items()},
               "configs": self.registry.sources, "vote_url": self.vote_url}
        for k, d in self.domains.items():
            out["domains"][k] = {
                "label": d.cfg["label"], "about": d.cfg["about"], "reference_help": REFERENCE_HELP[k],
                "text_noun": d.cfg["text_noun"], "items": len(d.items),
                "atoms": d.atoms, "bench_atoms": d.bench_atoms, "questions": d.questions,
                "deciders": [{"name": n, "label": decider_label(n),
                              "family": "cascade" if n.startswith("cascade:") else dm.get(n, {}).get("family", "live"),
                              "live": self.registry.get(n) is not None,
                              "params": dm.get(n, {}).get("params")} for n in d.deciders],
                "references": [{"name": r, "label": REFERENCES.get(r) or decider_label(r)} for r in d.refs],
                "examples": d.cfg["examples"],
                "plan_queries": self.plan_queries(d),
            }
        return out

    def health(self, max_age: float = 0.0) -> dict:
        """Each live decider: {ok, url, model, detail}. Unreachable deciders fall back to recorded decisions."""
        import asyncio
        if max_age and time.time() - self.health_at < max_age:
            return self.health_cache

        async def go():
            names = list(self.registry.backends)
            res = await asyncio.gather(*(self.registry.backends[n].health() for n in names))
            return dict(zip(names, res))
        try:
            res = asyncio.run(go())
        except Exception as e:      # noqa: BLE001
            res = {n: {"ok": False, "detail": str(e)[:200]} for n in self.registry.backends}
        out = {}
        for n, r in res.items():
            b = self.registry.backends[n]
            out[n] = {"ok": bool(r.get("ok")), "url": b.url, "model": b.model, "laptop": n == "nli-deberta",
                      "detail": r.get("detail") if r.get("ok") else str(r.get("detail"))[:200]}
        self.health_cache, self.health_at = out, time.time()
        return out

    def require_live(self, name: str) -> None:
        """Fail fast, with what to do, when a query needs a live decider that does not answer."""
        b = self.registry.get(name)
        if b is None:
            raise ValueError(f"{decider_label(name)} has no live endpoint here, so it can decide only what it has "
                             f"recorded. Pick a decider marked live, or start the demo with --live.")
        h_ = self.health(max_age=0).get(name, {})
        if not h_.get("ok"):
            how = ("start it with `decide-sql serve` in a second terminal (or restart the demo with "
                   "`decide-sql demo --live`)") if name == "nli-deberta" else "check the server in your configuration"
            raise ValueError(f"{decider_label(name)} does not answer at {b.url}: {how}.")

    # ================================================================== 1. ask
    def explain(self, domain: str, decider: str, sql: str) -> dict:
        d = self.domains[domain]
        eng = d.engine(decider)
        info = eng.explain(sql)
        n_dec, n_txt = info["decisions"], info["texts"]
        dm = bundle.deciders()
        rows = []
        for name in ["pplx-decider", "pplx-flash", "elephant-1", "nli-deberta", "llama-3.1-405b-token",
                     "gpt-4.1", "gemini-2.5-flash"]:
            m = dm.get(name, {})
            per = (m.get("per_domain") or {}).get(domain) or {}
            tin = per.get("in_tokens") if per else m.get("in_tokens")
            tout = per.get("out_tokens") if per else m.get("out_tokens")
            tokens = None if tin is None else (tin + (tout or 0)) * n_dec
            usd = None
            if "usd_per_decision" in m:
                usd = m["usd_per_decision"] * n_dec
            elif "usd_per_m_in" in m and tin is not None:
                usd = m["usd_per_m_in"] * tin * n_dec / 1e6
            st = store_for(name, d.key)
            have = sum(sum(1 for i in eng.probe[qd["question"]] if i in st.get(qd["question"]))
                       for qd in info["questions"])
            rows.append({"decider": name, "label": decider_label(name), "family": m.get("family"),
                         "params": m.get("params"), "tokens": tokens, "usd": usd, "recorded": int(have),
                         "live": self.registry.get(name) is not None,
                         "laptop": name == "nli-deberta"})
        return {**info, "decider": decider, "label": decider_label(decider), "cost": rows,
                "live": self.registry.get(eng.primary) is not None, "texts": n_txt}

    def run(self, domain: str, decider: str, sql: str, pack: bool = True) -> dict:
        """Decide a query's missing decisions live, in the background; poll job(id)."""
        d = self.domains[domain]
        eng = d.engine(decider)
        info, items = eng.misses(sql, pack)          # DuckDB work: here, in the request's worker
        if items:
            self.require_live(eng.primary)
        jid = uuid.uuid4().hex[:10]
        job = {"id": jid, "state": "running", "done": 0, "total": len(items), "t0": time.time(),
               "decisions": info["missing"], "decider": decider_label(eng.primary)}
        self.jobs[jid] = job

        def progress(done, total):
            job["done"], job["total"] = done, total

        def work():
            try:
                job["result"] = jsonable(eng.fetch(items, progress=progress))
                job["state"] = "done"
            except Exception as e:      # noqa: BLE001
                job["state"], job["error"] = "error", str(e)[:500]
            job["seconds"] = time.time() - job["t0"]

        threading.Thread(target=work, daemon=True).start()
        return {"job": jid}

    def forget(self, domain: str, decider: str, alias: str) -> dict:
        """Forget a decider's live decisions for a predicate of your own (recorded ones stay), so a live run can be
        shown again."""
        d = self.domains[domain]
        if alias in d.questions:
            raise ValueError("recorded predicates are not forgotten")
        return {"forgotten": store_for(decider, d.key).forget(d.question(alias))}

    def job(self, jid: str) -> dict:
        j = self.jobs.get(jid, {"state": "unknown"})
        return {k: v for k, v in j.items() if k != "t0"} | {"elapsed": time.time() - j.get("t0", time.time())}

    def ask(self, domain: str, decider: str, labels: str, reference: str, sql: str, threshold: float = 0.5) -> dict:
        d = self.domains[domain]
        aliases = sorted(set(ATOM_RE.findall(sql)))
        eng = d.engine(decider)
        d.set_maps(eng, decider, labels, aliases)
        eng.band_hits = 0
        calls0 = eng.calls
        t0 = time.time()
        df = eng.df(sql)
        ms = (time.time() - t0) * 1000
        missing = eng.missing
        summary = {"rows": len(df), "ms": round(ms, 1), "model_calls": eng.calls - calls0, "missing": missing,
                   "band_hits": eng.band_hits, "aliases": aliases,
                   "new_predicates": [a for a in aliases if a not in d.questions]}
        if df.empty:
            return {"columns": list(df.columns), "rows": [], "summary": summary}
        key = df.columns[0]
        kind = "set" if "p" in df.columns else ("value" if "expected" in df.columns else "rows")
        summary["kind"] = kind
        ref = None
        ref_note = None
        if reference and kind != "rows":
            if summary["new_predicates"]:
                ref_note = "no reference for a predicate of your own: label its texts in Calibrate"
            else:
                reng = d.ref_engine(reference)
                rdf = reng.df(sql)
                if reng.missing:
                    ref_note = f"the reference has no label for {reng.missing:,} of the decisions"
                ref = rdf
        summary["reference"] = reference
        summary["reference_label"] = REFERENCES.get(reference) or decider_label(reference)
        summary["reference_note"] = ref_note
        keys = df[key].astype(str).values
        rows = []
        if kind == "set":
            P = df.p.astype(float).values                     # NaN: an answer that rests on a missing decision
            refin = None
            if ref is not None:                               # 1, 0, or NaN where the reference has no answer
                rm = dict(zip(ref[ref.columns[0]].astype(str), ref.p.astype(float)))
                rp = np.array([rm.get(k, np.nan) for k in keys], float)
                refin = np.where(np.isnan(rp), np.nan, (rp > 0.5).astype(float))
            summary.update(set_stats(P, refin, threshold))
            summary["curve"] = curve(P, refin)
            for i in range(len(df)):
                known = not np.isnan(P[i])
                rows.append({"key": keys[i], "cells": [jsonable(x) for x in df.iloc[i].values],
                             "p": float(P[i]) if known else None, "in": bool(P[i] > threshold) if known else None,
                             "ref": None if refin is None or np.isnan(refin[i]) else bool(refin[i])})
        elif kind == "value":
            E = df.expected.astype(float).values
            V = df["var"].astype(float).values if "var" in df.columns else None
            rv = None
            if ref is not None:
                rm = dict(zip(ref[ref.columns[0]].astype(str), ref.expected.astype(float)))
                rv = np.array([rm.get(k, np.nan) for k in keys], float)
                ev = ~np.isnan(E) & ~np.isnan(rv)             # groups with an expected value and a reference value
                summary["evaluated"] = int(ev.sum())
                if ev.any():
                    summary["rel_error"] = float(np.mean(np.abs(E[ev] - rv[ev]) / np.maximum(np.abs(rv[ev]), 1)))
                    if V is not None:
                        ev &= ~np.isnan(V)
                        lo, hi = E - 1.96 * np.sqrt(V), E + 1.96 * np.sqrt(V)
                        if ev.any():
                            summary["covered"] = float(np.mean((rv[ev] >= lo[ev]) & (rv[ev] <= hi[ev])))
            summary["unknown"] = int(np.isnan(E).sum())
            for i in range(len(df)):
                r = {"key": keys[i], "cells": [jsonable(x) for x in df.iloc[i].values], "value": jsonable(E[i])}
                if V is not None and not np.isnan(V[i]) and not np.isnan(E[i]):
                    s = float(np.sqrt(max(V[i], 0)))
                    r["lo"], r["hi"] = float(E[i] - 1.96 * s), float(E[i] + 1.96 * s)
                if rv is not None:
                    r["ref_value"] = jsonable(rv[i])
                rows.append(r)
        else:
            for i in range(min(len(df), 500)):
                rows.append({"key": keys[i], "cells": [jsonable(x) for x in df.iloc[i].values]})
        return {"columns": list(df.columns), "key": key, "rows": rows, "summary": summary}

    def lineage(self, domain: str, decider: str, labels: str, sql: str, key_col: str, key: str) -> dict:
        """The decisions behind one answer: every text of the answer (its vehicle's complaints, its movie's reviews,
        ...) from the domain's lineage query for the answer's key. That is the lineage of the example queries, whatever
        their predicates; a query with other joins, filters or grouping has another lineage, so none is shown."""
        d = self.domains[domain]
        q = d.cfg["lineage"].get(key_col)
        if q is None:
            return {"error": f"no lineage for answers keyed by '{key_col}'", "decisions": []}
        if query_shape(sql) not in {query_shape(x["sql"]) for x in d.cfg["examples"]}:
            return {"error": "The lineage panel lists every text of an answer, which is the lineage of the example "
                             "queries with any predicates. This query changes their joins, filters or grouping, so "
                             "its lineage is not shown.", "decisions": []}
        con = duckdb.connect(str(datasets.ensure(domain)), read_only=True)
        ids = [int(i) for i in con.execute(q, [key]).df().item_id.astype(np.int64) if int(i) in d.text]
        con.close()
        aliases = sorted(set(ATOM_RE.findall(sql))) or d.bench_atoms
        eng = d.engine(decider)
        d.set_maps(eng, decider, labels, aliases)
        texts = [d.text[i] for i in ids]
        pos = [int(d.pos[i]) for i in ids]
        out = []
        for a in aliases:
            raw = eng.prob(texts, a, calibrated=False)
            cal = eng.prob(texts, a, calibrated=True)
            for j, i in enumerate(ids):
                rec = {"item": i, "pos": pos[j], "atom": a, "text": clean(d.text[i]), "ctx": d.ctx.get(i, ""),
                       "p": jsonable(raw[j]), "q": jsonable(cal[j]), "refs": self.refs_of(d, pos[j], a)}
                out.append(rec)
        out.sort(key=lambda x: (-(min(x["q"], 1 - x["q"]) if x["q"] is not None else -1), -(x["q"] or 0)))
        return {"decisions": out[:80], "total": len(out), "items": len(ids), "aliases": aliases,
                "label": d.answer_label(key)}

    @staticmethod
    def refs_of(d: Domain, pos: int, atom: str) -> dict:
        r = {}
        if atom in d.data:
            r["data"] = int(d.data[atom][pos])
        if (pos, atom) in d.tref.index:
            t = d.tref.loc[(pos, atom)]
            r["text"] = {"final": t["final_label"], "value": jsonable(t["value"]), "ambiguous": bool(t["ambiguous"]),
                         "readers": [t["a1_label"], t["a2_label"]], "adjudicator": t["adj_label"],
                         "reasons": [x for x in [t.get("a1_reason"), t.get("a2_reason"), t.get("adj_reason")]
                                     if isinstance(x, str) and x]}
        for llm in LLM_REFS:
            rec = bundle.recorded(d.key, llm).get(atom)
            if rec is not None:
                code = int(rec[1][pos])
                r[llm] = {1: "yes", 0: "no", -2: "refused", -1: "unparsed"}.get(code, None)
        return r

    # ================================================================== 2. calibrate
    def calib_sample(self, domain: str, decider: str, alias: str, reference: str, n: int, seed: int) -> dict:
        d = self.domains[domain]
        base = decider.split(">")[0][8:] if decider.startswith("cascade:") else decider
        p = d.raw(base, alias)
        ok = np.flatnonzero(~np.isnan(p))
        if len(ok) < n:
            raise ValueError(f"{decider_label(base)} has decided only {len(ok)} texts for this predicate: run a query "
                             f"that uses it first")
        idx, w = stratified_sample(p[ok], n, np.random.default_rng(seed))
        sel = ok[idx]
        y = d.refs.get(reference, {}).get(alias) if alias in d.questions else None
        items = []
        for k in np.argsort(p[sel]):
            i = int(sel[k])
            iid = int(d.ids[i])
            items.append({"pos": i, "item": iid, "text": clean(d.text[iid]), "ctx": d.ctx.get(iid, ""),
                          "p": float(p[i]), "w": float(w[k]),
                          "label": None if y is None or np.isnan(y[i]) else int(y[i])})
        return {"decider": base, "alias": alias, "question": d.question(alias), "items": items,
                "has_reference": y is not None, "decided": int(len(ok))}

    def calib_fit(self, domain: str, decider: str, alias: str, items: list[dict], reference: str, labels: str,
                  query: str) -> dict:
        d = self.domains[domain]
        base = decider.split(">")[0][8:] if decider.startswith("cascade:") else decider
        q = d.question(alias)
        p_all = d.raw(base, alias)
        pos = np.array([it["pos"] for it in items], int)
        y = np.array([int(it["label"]) for it in items], int)
        w = np.array([it.get("w", 1.0) for it in items], float)
        # inverse-inclusion weights scaled to a mean of 1: with a few labels the penalty then keeps the map from
        # fitting the sample (the 200-label default maps use the raw weights)
        new = platt(p_all[pos], y, w / w.mean())
        # "before" is the map the current choice of labels applies: none, the 200-label default map, or yours
        before = None
        if labels == "yours":
            before = d.maps.get((base, q, "yours"))
            if before is None and alias in d.questions:
                before = d.default_map(base, alias, "data")
        elif labels in ("data", "text") and alias in d.questions:
            before = d.default_map(base, alias, labels)
        out = {"map": new, "labels": int(len(y))}
        yref = d.refs.get(reference, {}).get(alias) if alias in d.questions else None
        test = ~np.isnan(p_all)
        test[pos] = False
        if yref is not None:
            test &= ~np.isnan(yref)
            out["before"] = reliability(apply_map(before, p_all[test]), yref[test])
            out["after"] = reliability(apply_map(new, p_all[test]), yref[test])
            out["scored_on"] = int(test.sum())
        else:
            out["before"] = reliability(apply_map(before, p_all[pos]), y)
            out["after"] = reliability(apply_map(new, p_all[pos]), y)
            out["scored_on"] = int(len(y))
            out["note"] = "no reference for this predicate: the diagram uses your labels"
        if query:
            eff = {}
            old = d.maps.get((base, q, "yours"))
            for tag, m in [("before", before), ("after", new)]:
                d.maps[(base, q, "yours")] = m
                r = self.ask(domain, decider, "yours", reference, query)
                s = r["summary"]
                eff[tag] = {"answers": s.get("answers"), "errors": s.get("errors"),
                            "expected_errors": s.get("expected_errors"), "rel_error": s.get("rel_error"),
                            "set": {x["key"]: x for x in r["rows"]}, "ms": s.get("ms"),
                            "calls": s.get("model_calls")}
            d.maps[(base, q, "yours")] = old
            b, a = eff["before"]["set"], eff["after"]["set"]
            entered = [{"key": k, "label": d.answer_label(k), "ref": a[k].get("ref")} for k in a
                       if a[k].get("in") and not (b.get(k) or {}).get("in")]
            left = [{"key": k, "label": d.answer_label(k), "ref": b[k].get("ref")} for k in b
                    if b[k].get("in") and not (a.get(k) or {}).get("in")]
            for tag in eff:
                eff[tag].pop("set")
            out["effect"] = {**eff, "entered": entered[:10], "left": left[:10], "n_entered": len(entered),
                             "n_left": len(left)}
        d.maps[(base, q, "yours")] = new
        return out

    def calib_reset(self, domain: str, decider: str, alias: str) -> dict:
        d = self.domains[domain]
        base = decider.split(">")[0][8:] if decider.startswith("cascade:") else decider
        d.maps.pop((base, d.question(alias), "yours"), None)
        return {"ok": True}

    # ================================================================== 3. who decides
    def leaderboard(self, domain: str, labels: str, reference: str) -> dict:
        lb = bundle.leaderboard()
        lb = lb[lb.domain == domain]
        cfg = CONFIG_OF.get((labels, reference))
        dm = bundle.deciders()

        def table(cfg):
            t = lb[(lb.config == cfg[0]) & (lb.score == cfg[1])].copy()
            t = t.sort_values("err").reset_index(drop=True)
            t["rank"] = np.arange(1, len(t) + 1)
            return t

        if cfg is None:
            return {"rows": [], "note": "DecideBench has no results for this combination of labels and reference",
                    "combos": [list(k) for k in CONFIG_OF]}
        t = table(cfg)
        n_engines = int((~t.family.str.startswith("baseline")).sum())
        rows = []
        for r in t.itertuples():
            m = dm.get(r.decider, {})
            per = (m.get("per_domain") or {}).get(domain) or {}
            tin = per.get("in_tokens", m.get("in_tokens"))
            tout = per.get("out_tokens", m.get("out_tokens"))
            usd = m.get("usd_per_decision")
            if usd is None and "usd_per_m_in" in m and tin:
                usd = m["usd_per_m_in"] * tin / 1e6
            rows.append({"decider": r.decider, "label": m.get("label", r.decider), "family": fam(r.family),
                         "err": r.err, "lo": r.lo, "hi": r.hi, "rank": int(r.rank), "draws": int(r.draws),
                         "tokens_per_1k": None if tin is None else (tin + (tout or 0)) * 1000,
                         "usd_per_1k": None if usd is None else usd * 1000, "params": m.get("params"),
                         "vendor": m.get("vendor")})
        ranks = {}
        for combo, c in CONFIG_OF.items():
            tt = table(c)
            tt = tt[~tt.family.str.startswith("baseline")].reset_index(drop=True)
            if len(tt):
                tt["rank"] = np.arange(1, len(tt) + 1)
                ranks["|".join(combo)] = {r.decider: int(r.rank) for r in tt.itertuples()}
        return {"rows": rows, "config": cfg, "engines": n_engines, "ranks": ranks,
                "reference_label": REFERENCES.get(reference), "labels_label": LABELS.get(labels, labels)}

    # ------------------------------------------------------------------ the game
    def game_next(self, domain: str, seed: int | None = None) -> dict:
        d = self.domains[domain]
        rng = np.random.default_rng(seed)
        cands = []
        for a in d.bench_atoms:
            gold = d.data[a]
            t = d.tref.xs(a, level="atom") if a in d.tref.index.get_level_values("atom") else None
            if t is None:
                continue
            v = t.value.reindex(np.arange(len(d.items))).values
            amb = t.ambiguous.reindex(np.arange(len(d.items))).fillna(False).values.astype(bool)
            dis = np.flatnonzero((~np.isnan(v) & (v != gold)) | amb)
            cands += [(int(i), a) for i in dis]
        if not cands:
            raise ValueError(f"no disputed decisions in {d.cfg['label']}")
        i, a = cands[int(rng.integers(len(cands)))]
        iid = int(d.ids[i])
        return {"domain": domain, "pos": i, "item": iid, "atom": a, "question": d.question(a),
                "text": clean(d.text[iid]), "ctx": d.ctx.get(iid, ""), "candidates": len(cands)}

    def game_vote(self, domain: str, pos: int, atom: str, vote: str, voter: str = "") -> dict:
        d = self.domains[domain]
        if vote not in ("yes", "no", "unsure"):
            raise ValueError(f"a vote is yes, no or unsure, not {vote!r}")
        if voter != "tour":         # the guided tour shows the reveal but leaves the tally alone
            rec = {"t": time.time(), "domain": domain, "pos": pos, "item": int(d.ids[pos]), "atom": atom, "vote": vote,
                   "voter": voter[:40]}
            with open(self.votes_path, "a") as f:
                f.write(json.dumps(rec) + "\n")
        refs = self.refs_of(d, pos, atom)
        p = d.raw("pplx-decider", atom)[pos]
        m = d.default_map("pplx-decider", atom, "data")
        return {"refs": refs, "pplx": {"p": jsonable(p), "q": jsonable(apply_map(m, [p])[0]) if m else None},
                "tally": self.game_tally(domain)}

    def game_tally(self, domain: str | None = None) -> dict:
        votes = []
        if self.votes_path.exists():
            votes = [json.loads(x) for x in self.votes_path.read_text().splitlines() if x.strip()]
        votes = [v for v in votes if domain is None or v["domain"] == domain]
        t = {"votes": len(votes), "with_data": 0, "with_text": 0, "cant_tell": 0, "both": 0, "vote_url": self.vote_url}
        for v in votes:
            dd = self.domains.get(v["domain"])
            if dd is None:
                continue
            if v["vote"] == "unsure":
                t["cant_tell"] += 1
                continue
            y = 1 if v["vote"] == "yes" else 0
            g = int(dd.data[v["atom"]][v["pos"]])
            tv = dd.tref.loc[(v["pos"], v["atom"])].value if (v["pos"], v["atom"]) in dd.tref.index else np.nan
            if y == g and y == tv:
                t["both"] += 1
            elif y == g:
                t["with_data"] += 1
            elif y == tv:
                t["with_text"] += 1
        return t

    # ================================================================== 4. plan
    @staticmethod
    def plan_queries(d: Domain) -> list[dict]:
        out = []
        for c in d.compiled():
            if c.kind == "set" and c.inst.template in ("T2", "T3", "T4", "T5") and 20 <= c.G <= 1500:
                out.append({"qid": c.inst.qid, "template": c.inst.template, "description": c.inst.description,
                            "answers": int(c.G), "decisions": int(c.n_decisions)})
        return out

    def plan_start(self, domain: str, decider: str, labels: str, reference: str, qid: str, budget: int) -> dict:
        d = self.domains[domain]
        if decider.startswith("cascade:") or bundle.deciders().get(decider, {}).get("family") != "decision model":
            decider = "pplx-decider"
        p = Plan(d, decider, labels if labels in ("data", "text") else "data", reference, qid, budget)
        sid = uuid.uuid4().hex[:10]
        self.plans[sid] = p
        return {"session": sid, **p.view()}

    def plan_label(self, sid: str, label: int | None, auto: int = 0) -> dict:
        p = self.plans[sid]
        if auto:
            for _ in range(auto):
                nxt = p.next()
                if nxt is None:
                    break
                p.label(nxt["pos"], nxt["atom"], nxt["ref"])
        elif label is not None:
            nxt = p.next()
            if nxt is not None:
                p.label(nxt["pos"], nxt["atom"], int(label))
        return {"session": sid, **p.view()}


def fam(f: str) -> str:
    return {"decision model": "decision model", "frontier LLM": "hosted LLM", "frontier LLM logprob": "hosted LLM",
            "LLM": "open LLM", "LLM few-shot": "open LLM", "LLM logprob": "open LLM",
            "baseline zero-shot": "small model", "baseline trained": "small trained model"}.get(f, f)


def query_shape(sql: str) -> str:
    """A query with its string literals (the predicates) blanked and its spacing and case normalized."""
    s = re.sub(r"'(?:[^']|'')*'", "?", sql)
    return re.sub(r"\s+", " ", s).strip().rstrip(";").strip().lower()


def set_stats(P: np.ndarray, refin: np.ndarray | None, t: float) -> dict:
    """The answer set {P > t} of a set query and what can be said about it from the probabilities alone (over the
    answers whose probability is known) and, given refin (1 / 0 / NaN per candidate), against a reference (over the
    answers known on both sides).

    expected_precision is E[precision] of the returned set. recall_estimate = sum of P in the set / sum of all P is a
    ratio of expected counts, not E[recall]: for P = (1, 0.5) and a set holding the first answer it is 2/3, while the
    expected recall is 3/4."""
    P = np.asarray(P, float)
    known = ~np.isnan(P)
    Pk = P[known]
    ans = Pk > t
    n = int(ans.sum())
    tot = float(Pk.sum())
    e_tp = float(Pk[ans].sum())
    out = {"answers": n, "threshold": t, "unknown": int((~known).sum()),
           "expected_errors": float((1 - Pk[ans]).sum() + Pk[~ans].sum()),
           "expected_precision": e_tp / n if n else None, "recall_estimate": e_tp / tot if tot else None,
           "expected_size": tot}
    if refin is not None:
        R = np.asarray(refin, float)
        ev = known & ~np.isnan(R)
        a, r = P[ev] > t, R[ev] > 0.5
        tp, n_ref = int((a & r).sum()), int(r.sum())
        out.update({"evaluated": int(ev.sum()), "ref_unknown": int((known & np.isnan(R)).sum()),
                    "ref_answers": n_ref, "errors": int((a != r).sum()),
                    "fp": int((a & ~r).sum()), "fn": int((~a & r).sum()),
                    "precision": tp / int(a.sum()) if a.sum() else None, "recall": tp / n_ref if n_ref else None})
    return out


def curve(P: np.ndarray, refin: np.ndarray | None) -> list[dict]:
    pts = []
    for t in np.round(np.linspace(0.05, 0.95, 19), 2):
        s = set_stats(P, refin, float(t))
        pts.append({k: s.get(k) for k in ["threshold", "answers", "expected_precision", "recall_estimate",
                                          "precision", "recall", "errors", "expected_errors"]})
    return pts


class Plan:
    """A labeling session on one set query: one decision model's calibrated probabilities, labels from the chosen
    reference replacing decisions as they come, and the expected error of the answer (sum of min(P, 1 - P)).

    The planner ranks events (an item in one answer's lineage) by the expected reduction of their answer's error and
    proposes the best one; its label is stored per item and predicate, so it applies to every answer the item is in.
    A decision the decider does not have enters at 0.5 (`missing`). Where the reference has no label for an item, the
    automatic curves ask for it but cannot use it (`unavailable`), and answers that rest on such an item are left out
    of the actual errors (`evaluated` counts the rest)."""

    def __init__(self, d: Domain, decider: str, labels: str, reference: str, qid: str, budget: int):
        self.d, self.decider, self.budget = d, decider, budget
        self.c = next(c for c in d.compiled() if c.inst.qid == qid)
        self.reference = reference if reference in d.refs else "data"
        self.S0 = {}
        self.missing = 0
        for a in set(self.c.atom):
            m = d.default_map(decider, a, labels)
            p = d.raw(decider, a)
            items = np.unique(self.c.item[self.c.atom == a])
            self.missing += int(np.isnan(p[items]).sum())
            self.S0[a] = np.nan_to_num(apply_map(m, p), nan=0.5)
        R = d.refs[self.reference]
        self.truth_S = {a: np.asarray(R[a], float) for a in self.S0}          # NaN: no reference label
        ev_unknown = np.isnan(self.c.values(self.truth_S))
        self.truth_known = np.bincount(self.c.group, weights=ev_unknown, minlength=self.c.G) == 0
        self.truth = self.c.ref({a: np.nan_to_num(v, nan=0.0) for a, v in self.truth_S.items()})
        self.labeled: dict[tuple[int, str], int | None] = {}
        self.user_path = [self.measure()]
        self.curves = {"planner": self.auto_curve("planner"), "band": self.auto_curve("band")}

    def state(self, labeled=None) -> dict:
        labeled = self.labeled if labeled is None else labeled
        S = {a: v.copy() for a, v in self.S0.items()}
        for (i, a), y in labeled.items():
            if y is not None:                     # None: asked, but the reference has no label
                S[a][i] = y
        return S

    def measure(self, labeled=None) -> dict:
        lab = self.labeled if labeled is None else labeled
        S = self.state(labeled)
        P = self.c.prob(S)
        ans = P > 0.5
        k = self.truth_known
        return {"labels": len(lab), "unavailable": sum(1 for y in lab.values() if y is None),
                "expected": float(np.minimum(P, 1 - P).sum()), "actual": int((ans[k] != self.truth[k]).sum()),
                "evaluated": int(k.sum()), "answers": int(ans.sum())}

    def next(self, labeled=None) -> dict | None:
        labeled = self.labeled if labeled is None else labeled
        S = self.state(labeled)
        v = self.c.values(S)
        res = np.array([(int(i), a) in labeled for i, a in zip(self.c.item, self.c.atom)])
        g = gains(self.c.query(), v, res)
        if not np.isfinite(g).any():
            return None
        e = int(np.argmax(g))
        i, a = int(self.c.item[e]), str(self.c.atom[e])
        iid = int(self.d.ids[i])
        return {"pos": i, "atom": a, "item": iid, "text": clean(self.d.text.get(iid, "")),
                "ctx": self.d.ctx.get(iid, ""), "question": self.d.question(a), "q": float(self.S0[a][i]),
                "gain": float(g[e]), "ref": self.ref_label(i, a),
                "answer": self.d.answer_label(str(self.c.keys[self.c.group[e]])),
                "refs": App.refs_of(self.d, i, a)}

    def ref_label(self, i: int, a: str) -> int | None:
        v = self.truth_S[a][i]
        return None if np.isnan(v) else int(v)

    def label(self, i: int, a: str, y: int | None) -> None:
        self.labeled[(i, a)] = None if y is None else int(y)
        self.user_path.append(self.measure())

    def auto_curve(self, how: str) -> list[dict]:
        labeled: dict = {}
        pts = [self.measure(labeled)]
        if how == "band":
            cand = sorted(set(zip(self.c.item.tolist(), self.c.atom.tolist())),
                          key=lambda x: abs(self.S0[x[1]][x[0]] - 0.5))
            for i, a in cand[:self.budget]:
                labeled[(i, a)] = self.ref_label(i, a)
                pts.append(self.measure(labeled))
        else:
            for _ in range(self.budget):
                n = self.next(labeled)
                if n is None:
                    break
                labeled[(n["pos"], n["atom"])] = n["ref"]
                pts.append(self.measure(labeled))
        return pts

    def view(self) -> dict:
        S = self.state()
        P = self.c.prob(S)
        top = np.argsort(-np.minimum(P, 1 - P))[:12]
        answers = [{"key": str(self.c.keys[g]), "label": self.d.answer_label(str(self.c.keys[g])), "P": float(P[g]),
                    "truth": bool(self.truth[g]) if self.truth_known[g] else None} for g in top]
        return {"query": self.c.inst.description, "qid": self.c.inst.qid, "decider": decider_label(self.decider),
                "reference": REFERENCES.get(self.reference, self.reference),
                "answers_total": int(self.c.G), "decisions": int(self.c.n_decisions), "budget": self.budget,
                "missing": self.missing, "evaluated": int(self.truth_known.sum()),
                "curves": self.curves, "user": self.user_path, "now": self.user_path[-1], "next": self.next(),
                "uncertain": answers}
