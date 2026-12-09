# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""DecideSQL: semantic SQL on DuckDB whose predicates are answered by decision models.

    from decide_sql import DecideSQL
    db = DecideSQL("vehicles", decider="pplx-decider")
    db.df('''SELECT v.make, v.model, p_any(decide(c.narrative, 'fire')) AS p
             FROM vehicle v JOIN complaint c USING (vid) GROUP BY ALL ORDER BY p DESC''')

SQL functions (vectorized: DuckDB hands over Arrow batches; the engine deduplicates them and asks the decider once per
distinct text and question that the decision store does not have):
    decide(text, question)       P(yes), calibrated when a map is registered for the decider and question
    decide_raw(text, question)   P(yes) as the decider returns it
A question is a domain's predicate name ('fire', 'towed', 'positive', ...), or any phrase or question in words.
The store keeps one decision per text and question, so rows with identical texts get the same probability; in the
probabilistic model each row's item and predicate is still its own event.
Macros for answers under independent events, one row per event in the group:
    p_any(p)   = 1 - product(1 - p)   an OR over a group (existence)
    p_none(p)  = product(1 - p)       its negation
    p_count(p) = sum(p)               the expected number of yes events
    p_var(p)   = sum(p * (1 - p))     the variance of that number
A refused or missing decision is NULL, never a no, and each macro is NULL for a group with a missing decision (an empty
group is a no: p_any 0, p_none 1, p_count and p_var 0). DuckDB's own sum() skips NULLs.

Deciders are recorded (the bundle's decisions of three decision models, six LLMs and small models), live (a decision
model or LLM behind an endpoint from the configuration, see deciders.py), or both: the store answers what it has and the
live backend the rest. `cascade:<model>><llm>@lo-hi` keeps the model's calibrated probability outside [lo, hi] and takes
the LLM's recorded decision inside it.
"""

from __future__ import annotations

import asyncio
import re
import threading
import time
import weakref
from collections import defaultdict

import duckdb
import numpy as np
import pandas as pd
import pyarrow as pa

try:                        # DuckDB 1.4 and later
    from duckdb.sqltypes import DOUBLE, VARCHAR
except ImportError:         # earlier releases
    from duckdb.typing import DOUBLE, VARCHAR

from . import bundle, datasets
from .calibration import apply_map
from .deciders import Registry
from .store import Store
from .util import h

# the answer aggregates; each becomes NULL when a decision in the group is NULL (see the module docstring)
MACROS = {
    "p_any": "1 - coalesce(product(1 - p), 1)",
    "p_none": "coalesce(product(1 - p), 1)",
    "p_count": "coalesce(sum(p), 0)",
    "p_var": "coalesce(sum(p * (1 - p)), 0)",
}

_STORES: dict[str, Store] = {}
_FILLED: set[tuple[str, str]] = set()
_LOCK = threading.Lock()


def store_for(decider: str, domain: str | None) -> Store:
    """The process-wide store of a decider, holding its live decisions (persisted) and, for a bundle domain, its
    recorded decisions (in memory)."""
    with _LOCK:
        st = _STORES.get(decider)
        if st is None:
            st = _STORES[decider] = Store(decider)
        if domain and (decider, domain) not in _FILLED and decider in bundle.deciders():
            _FILLED.add((decider, domain))
            qs = bundle.questions().get(domain, {})
            ihs = bundle.items(domain).ih.values
            for atom, (p, _) in bundle.recorded(domain, decider).items():
                if atom not in qs:
                    continue
                ok = ~np.isnan(p)
                d = st.data.setdefault(h(qs[atom]), {})
                d.update(zip(ihs[ok], p[ok].astype(float)))
                st.questions[h(qs[atom])] = qs[atom]
        return st


def as_question(phrase: str) -> str:
    """A predicate in words as a decision question, in the benchmark's style."""
    s = phrase.strip()
    if s.lower().startswith("answer yes") or s.endswith("?"):
        return s
    s = s.rstrip(".")
    return f"Answer yes if, according to this text, {s[0].lower() + s[1:] if s else s}, and no otherwise."


class DecideSQL:
    """A DuckDB connection with the decide() functions.

    database  a bundled dataset ("vehicles", "movies", "products") or the path of a DuckDB database, opened read-only
    decider   the decider that answers decide(): a recorded one, one with a live endpoint, or a cascade
    config    live deciders: configuration names or TOML paths, a list or separated by commas ("local,gpu-server");
              "none" turns them off; by default $DECIDE_SQL_CONFIG
    registry  live deciders already loaded (instead of config)
    live      False answers from the decision store only
    maps      Platt maps per question, {question: (a, b)}, applied by decide(); empty by default, so decide() returns
              the decider's own probability until a map is registered
    threads   DuckDB's thread count
    external_access  False disables DuckDB's file and network access once the database is attached (no reading or
              writing other files, no new ATTACH, no extensions) and locks the configuration; the web interface does
              this. It restricts DuckDB only: it is no sandbox for untrusted SQL.
    """

    def __init__(self, database: str = "vehicles", decider: str = "pplx-decider", *, config: str | list | None = None,
                 registry: Registry | None = None, live: bool = True, maps: dict | None = None, threads: int = 2,
                 external_access: bool = True):
        self.domain = database if database in bundle.DOMAINS else None
        path = datasets.ensure(database) if self.domain else database
        self.con = duckdb.connect(":memory:")
        weakref.finalize(self, self.con.close)      # closed when collected or at exit, if close() was not called
        self.con.execute(f"SET threads = {threads}")
        self.con.execute(f"ATTACH '{path}' AS src (READ_ONLY)")
        self.con.execute("USE src")
        if registry is None:
            if isinstance(config, str):
                config = [c for c in config.split(",") if c and c != "none"]
            registry = Registry.load(config)
        self.registry = registry
        self.live = live
        self.questions = bundle.questions().get(self.domain, {}) if self.domain else {}
        self.maps: dict[str, tuple[float, float]] = maps if maps is not None else {}
        self.cascade = None
        self.set_decider(decider)
        self.calls = 0          # live decisions made
        self.call_s = 0.0
        self.missing = 0        # distinct (question, text) decisions of the last df() that are NULL: neither recorded
        self.missing_keys: set[tuple[str, str]] = set()     # nor answerable live, or refused
        self.band_hits = 0
        self.mode = "run"
        self.probe: dict[str, set] = defaultdict(set)
        self.probe_text: dict[str, str] = {}
        self.fetch_lock = threading.Lock()
        for name, fn in [("decide", self._udf_cal), ("decide_raw", self._udf_raw)]:
            self.con.create_function(name, fn, [VARCHAR, VARCHAR], DOUBLE, type="arrow", null_handling="special",
                                     side_effects=False)
        for name, body in MACROS.items():
            self.con.execute(f"CREATE OR REPLACE TEMP MACRO {name}(p) AS "
                             f"CASE WHEN count(*) > count(p) THEN NULL ELSE {body} END")
        if not external_access:
            self.con.execute("SET enable_external_access = false")
            self.con.execute("SET lock_configuration = true")

    # ------------------------------------------------------------------------------------------------ deciders
    def set_decider(self, decider: str) -> None:
        self.decider = decider
        self.cascade = None
        if decider.startswith("cascade:"):
            m = re.match(r"cascade:([^>]+)>([^@]+)@([0-9.]+)-([0-9.]+)$", decider)
            if not m:
                raise ValueError(f"bad cascade {decider!r}: cascade:<model>><llm>@lo-hi")
            self.cascade = (m.group(1), m.group(2), float(m.group(3)), float(m.group(4)))
            self.primary = m.group(1)
        else:
            self.primary = decider

    def question(self, alias: str) -> str:
        return self.questions.get(alias) or as_question(alias)

    def live_backend(self, decider: str):
        return self.registry.get(decider) if self.live else None

    # ------------------------------------------------------------------------------------------------ decisions
    def _fetch(self, decider: str, texts: list[str], question: str) -> np.ndarray:
        st = store_for(decider, self.domain)
        known = st.get(question)
        ihs = [h(t) for t in texts]
        if self.mode == "probe":
            for i, t in zip(ihs, texts):
                self.probe[question].add(i)
                self.probe_text[i] = t
            return np.full(len(texts), 0.5)
        miss = {i: t for i, t in zip(ihs, texts) if i not in known}
        backend = self.live_backend(decider)
        if miss and backend is not None:
            with self.fetch_lock:
                miss = {i: t for i, t in miss.items() if i not in known}
                if miss:
                    t0 = time.time()
                    res = asyncio.run(backend.decide([(t, [question]) for t in miss.values()]))
                    st.put(question, list(miss), [r.get(question) for r in res])
                    st.flush()
                    self.calls += len(miss)
                    self.call_s += time.time() - t0
        return np.array([known.get(i, np.nan) for i in ihs], float)

    def prob(self, texts: list[str], alias: str, calibrated: bool = True) -> np.ndarray:
        question = self.question(alias)
        p = self._fetch(self.primary, texts, question)
        if self.mode == "probe":            # Explain: the placeholder reaches the query as 0.5, never calibrated
            return p
        if calibrated:
            p = apply_map(self.maps.get(question), p)
        if self.cascade is not None and self.mode != "probe":
            _, llm, lo, hi = self.cascade
            band = (p >= lo) & (p <= hi)
            if band.any():
                j = self._fetch(llm, [t for t, b in zip(texts, band) if b], question)
                idx = np.flatnonzero(band)
                ok = ~np.isnan(j)
                p[idx[ok]] = j[ok]
                self.band_hits += int(ok.sum())
        nan = np.isnan(p)
        if nan.any():
            self.missing_keys.update((question, h(t)) for t, m in zip(texts, nan) if m)
            self.missing = len(self.missing_keys)
        return p

    def _udf(self, texts: pa.Array, questions: pa.Array, calibrated: bool) -> pa.Array:
        t, q = texts.to_pylist(), questions.to_pylist()
        out = np.full(len(t), np.nan)
        df = pd.DataFrame({"t": t, "q": q})
        ok = df.t.notna() & df.q.notna()
        for alias, g in df[ok].groupby("q", sort=False):
            out[g.index.values] = self.prob(g.t.tolist(), alias, calibrated)
        return pa.array(out, mask=np.isnan(out), type=pa.float64())

    def _udf_cal(self, texts, questions):
        return self._udf(texts, questions, True)

    def _udf_raw(self, texts, questions):
        return self._udf(texts, questions, False)

    # ------------------------------------------------------------------------------------------------ queries
    def sql(self, query: str, params: list | None = None):
        return self.con.execute(query, params) if params else self.con.sql(query)

    def df(self, query: str) -> pd.DataFrame:
        self.missing, self.missing_keys = 0, set()
        return self.con.execute(query).df()

    def explain(self, query: str) -> dict:
        """The decisions a query needs, without asking any model or writing to the store: the query runs once with
        every decision set to a placeholder of 0.5 (uncalibrated), and the engine records the decisions it reaches.

        This is a probe run, not a static analysis of the SQL. Its counts are exact when which decisions a query
        reaches does not depend on decisions, as in queries that carry probabilities to the answer. A filter, CASE,
        join or LIMIT on a decide() value sees 0.5 for every row instead: after `>= 0.5` every later decision is
        counted, after `> 0.5` none is, and neither is a bound in general.

        A decision is a distinct (text, question) pair of the primary decider: rows with identical texts share one.
        Packing may put several of a text's decisions in one request. For a cascade, the decisions sent to the second
        decider depend on the first decider's probabilities and are not counted. Returns the totals (decisions,
        recorded in the store, missing from it, texts) and the same per question."""
        self.mode = "probe"
        self.probe, self.probe_text = defaultdict(set), {}
        try:
            self.con.execute(query).fetchall()
        finally:
            self.mode = "run"
        out = {"questions": [], "decisions": 0, "recorded": 0, "missing": 0, "texts": len(self.probe_text),
               "decider": self.primary, "cascade": self.cascade is not None}
        st = store_for(self.primary, self.domain)
        for q, ihs in self.probe.items():
            have = st.get(q)
            n_rec = sum(1 for i in ihs if i in have)
            alias = next((a for a, x in self.questions.items() if x == q), None)
            out["questions"].append({"question": q, "alias": alias,
                                     "decisions": len(ihs), "recorded": n_rec, "missing": len(ihs) - n_rec})
            out["decisions"] += len(ihs)
            out["recorded"] += n_rec
            out["missing"] += len(ihs) - n_rec
        return out

    def misses(self, query: str, pack: bool = True) -> tuple[dict, list[tuple[str, list[str]]]]:
        """The query's explain() and the requests that would decide its missing decisions: one per text with all its
        missing questions (pack), or one per decision."""
        info = self.explain(query)
        st = store_for(self.primary, self.domain)
        by_text: dict[str, list[str]] = defaultdict(list)
        for q, ihs in self.probe.items():
            have = st.get(q)
            for i in ihs:
                if i not in have:
                    by_text[i].append(q)
        items = [(self.probe_text[i], qs) for i, qs in by_text.items()]
        if not pack:
            items = [(t, [q]) for t, qs in items for q in qs]
        return info, items

    def prefetch(self, query: str, pack: bool = True, progress=None) -> dict:
        """Decide a query's missing decisions on the live decider before running it. Calls progress(done, total)."""
        info, items = self.misses(query, pack)
        return {**info, **self.fetch(items, progress)}

    def fetch(self, items: list[tuple[str, list[str]]], progress=None) -> dict:
        """Ask the live decider (no DuckDB work: safe in a background thread) and record the answers."""
        if not items:
            return {"fetched": 0, "requests": 0, "seconds": 0.0}
        backend = self.live_backend(self.primary)
        st = store_for(self.primary, self.domain)
        if backend is None:
            raise RuntimeError(f"{len(items)} texts need decisions that {self.primary} has not recorded, and no "
                               f"live endpoint is configured for it")
        total = len(items)
        t0 = time.time()
        res = asyncio.run(backend.decide(items, progress=(lambda d: progress(d, total)) if progress else None))
        n = 0
        by_q: dict[str, tuple[list, list]] = defaultdict(lambda: ([], []))
        for (t, qs), r in zip(items, res):
            for q in qs:
                by_q[q][0].append(h(t))
                by_q[q][1].append(r.get(q))
        for q, (ihs, ps) in by_q.items():
            n += st.put(q, ihs, ps)
        st.flush()
        self.calls += n
        dt = time.time() - t0
        self.call_s += dt
        asked = sum(len(qs) for _, qs in items)
        return {"fetched": n, "failed": asked - n, "requests": total, "seconds": dt, "decider": self.primary}

    def close(self) -> None:
        """Store the live decisions and close the connection."""
        for st in _STORES.values():
            st.flush()
        self.con.close()

    def __enter__(self) -> DecideSQL:
        return self

    def __exit__(self, *exc) -> None:
        self.close()
