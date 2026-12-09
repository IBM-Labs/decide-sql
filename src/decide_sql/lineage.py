# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""Answers as functions of decisions: DecideBench's query instances, their lineage, and the label planner.

An instance's answers are conjunctions of (possibly negated) ORs of decisions (set queries), or a count, HAVING or
top-k over one OR group. Its lineage lists, per candidate answer, the decided items of each literal. With the
lineage as arrays, the answer under any assignment of probabilities (a decider, a calibration map, a reference, or
labels that replace decisions) is a few vectorized operations, which is what the Compare and Plan panels evaluate.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class Lit:
    rel: str               # SELECT ... AS ans, ... AS item_id: the answer and the item whose decision is an event
    atom: str
    neg: bool = False      # the event is NOT atom
    positive: bool = True  # EXISTS (True) or NOT EXISTS (False)


@dataclass
class Instance:
    qid: str
    template: str
    domain: str
    kind: str              # set | count | having | topk
    description: str
    lits: list
    sql_decide: str
    k: int | None = None
    params: dict = field(default_factory=dict)

    @classmethod
    def from_record(cls, r: dict) -> Instance:
        return cls(qid=r["qid"], template=r["template"], domain=r["domain"], kind=r["kind"],
                   description=r["description"], lits=[Lit(**L) for L in r["lits"]], sql_decide=r["sql_decide"],
                   k=r.get("k"), params=r.get("params", {}))

    @property
    def atoms(self) -> list[str]:
        return sorted({L.atom for L in self.lits})

    def lineage_sql(self) -> str:
        parts = [f"SELECT DISTINCT CAST(ans AS VARCHAR) AS ans, {i} AS lit, item_id FROM ({L.rel})"
                 for i, L in enumerate(self.lits)]
        return " UNION ALL ".join(parts)


@dataclass
class Query:
    pos: np.ndarray       # per literal: positive?
    group: np.ndarray     # per event: answer code
    lit: np.ndarray       # per event: literal index
    n_groups: int


def pb_tail(p, k: int) -> float:
    """P(sum of independent Bernoulli(p) >= k)."""
    if k <= 0:
        return 1.0
    d = np.zeros(k + 1)
    d[0] = 1.0
    for x in p:
        tail = d[k] + d[k - 1] * x
        d[1:k] = d[1:k] * (1 - x) + d[:k - 1] * x
        d[0] *= 1 - x
        d[k] = tail
    return float(d[k])


def lit_stats(Q: Query, q: np.ndarray, t: float = 0.5):
    G, L = Q.n_groups, len(Q.pos)
    lg = np.log(np.clip(1 - q, 1e-12, 1))
    key = Q.group * L + Q.lit
    log_none = np.bincount(key, weights=lg, minlength=G * L).reshape(G, L)
    acc = np.bincount(key, weights=(q >= t).astype(float), minlength=G * L).reshape(G, L)
    return lg, log_none, acc, 1 - np.exp(log_none)


def answer_prob(Q: Query, P: np.ndarray) -> np.ndarray:
    return np.where(Q.pos, P, 1 - P).prod(1)


def early_answers(Q: Query, acc: np.ndarray) -> np.ndarray:
    return np.where(Q.pos, acc > 0, acc == 0).all(1)


def best_threshold(Q: Query, q: np.ndarray) -> float:
    """The single per-decision threshold whose answers minimize the expected symmetric difference."""
    G, L = Q.n_groups, len(Q.pos)
    Pa = answer_prob(Q, lit_stats(Q, q)[3])
    maxq = np.full(G * L, -1.0)
    np.maximum.at(maxq, Q.group * L + Q.lit, q)
    maxq = maxq.reshape(G, L)
    mid = (q > 0.01) & (q < 0.99)
    grid = np.unique(np.concatenate([[0.5], np.quantile(q[mid], np.linspace(0, 1, 41)) if mid.any() else []]))
    best, best_t = np.inf, 0.5
    for t in grid:
        R = np.where(Q.pos, maxq >= t, maxq < t).all(1)
        e = np.where(R, 1 - Pa, Pa).sum()
        if e < best - 1e-9:
            best, best_t = e, float(t)
    return best_t


def _rest(M_: np.ndarray) -> np.ndarray:
    L = M_.shape[1]
    return np.stack([np.prod(np.delete(M_, l, 1), 1) if L > 1 else np.ones(M_.shape[0]) for l in range(L)], 1)


def loss(P: np.ndarray) -> np.ndarray:
    return np.minimum(P, 1 - P)


def gains(Q: Query, q: np.ndarray, resolved: np.ndarray) -> np.ndarray:
    """Per event: the expected reduction of the answer's expected error if the event were labeled (answers are
    decided at their probability, and a label sets the event to 0 or 1)."""
    g, l, sgn = Q.group, Q.lit, Q.pos[Q.lit]
    lg, log_none, _, P = lit_stats(Q, q)
    F = np.where(Q.pos, P, 1 - P)
    restF = _rest(F)[g, l]
    P_wo = 1 - np.exp(log_none[g, l] - lg)
    P_now = restF * F[g, l]
    P1 = restF * np.where(sgn, 1.0, 0.0)
    P0 = restF * np.where(sgn, P_wo, 1 - P_wo)
    gain = (loss(P_now) - (q * loss(P1) + (1 - q) * loss(P0))).astype(float)
    gain[resolved] = -np.inf
    return gain


class Compiled:
    """An instance's lineage as arrays over the domain's items: per event, its answer code, literal, item position,
    atom and negation. `S` maps each atom to an array of probabilities (or 0/1 labels) aligned with the items."""

    def __init__(self, inst: Instance, lin: pd.DataFrame, pos: pd.Series):
        self.inst = inst
        lin = lin.drop_duplicates(["ans", "lit", "item_id"])
        codes, self.keys = pd.factorize(lin.ans)
        self.group = codes.astype(np.int64)
        self.lit = lin.lit.values.astype(np.int64)
        item = pos.reindex(lin.item_id.values.astype(np.int64)).values
        if np.isnan(item.astype(float)).any():
            raise ValueError(f"{inst.qid}: lineage items outside the tier")
        self.item = item.astype(np.int64)
        self.atom = np.array([inst.lits[x].atom for x in self.lit])
        self.neg = np.array([inst.lits[x].neg for x in self.lit])
        self.pos = np.array([L.positive for L in inst.lits])
        self.G = len(self.keys)
        self.kind, self.k = inst.kind, inst.k

    @property
    def n_decisions(self) -> int:
        return len(set(zip(self.item.tolist(), self.atom.tolist())))

    def values(self, S: dict) -> np.ndarray:
        v = np.empty(len(self.item))
        for a in np.unique(self.atom):
            m = self.atom == a
            v[m] = S[a][self.item[m]]
        return np.where(self.neg, 1 - v, v)

    def query(self) -> Query:
        return Query(self.pos, self.group, self.lit, self.G)

    def prob(self, S: dict) -> np.ndarray:
        """Set queries: the probability of each candidate answer under independent decisions."""
        v = self.values(S)
        Q = self.query()
        return answer_prob(Q, lit_stats(Q, v)[3])

    def answer(self, S: dict, rule: str):
        """rule: hard (decisions at 0.5), tuned (sets: the best single threshold), prob (decide at the answer)."""
        v = self.values(S)
        Q = self.query()
        if self.kind == "set":
            if rule == "prob":
                return answer_prob(Q, lit_stats(Q, v)[3]) > 0.5
            t = best_threshold(Q, v) if rule == "tuned" else 0.5
            return early_answers(Q, lit_stats(Q, v, t)[2])
        if rule == "prob":
            if self.kind == "having":
                out = np.zeros(self.G, bool)
                for gi in range(self.G):
                    out[gi] = pb_tail(v[self.group == gi].tolist(), self.k) > 0.5
                return out
            return np.bincount(self.group, weights=v, minlength=self.G)
        hard = np.bincount(self.group, weights=(v >= 0.5).astype(float), minlength=self.G)
        if self.kind == "having":
            return hard >= self.k
        if self.kind == "topk":
            return hard + 1e-6 * np.bincount(self.group, weights=v, minlength=self.G) / max(1, len(v))
        return hard

    def ref(self, S: dict):
        if self.kind == "topk":
            return np.bincount(self.group, weights=(self.values(S) >= 0.5).astype(float), minlength=self.G)
        return self.answer(S, "hard")

    def score(self, ans, ref) -> tuple[float, float]:
        """(loss, quality): sets and HAVING: (symmetric difference, F1); counts: (mean relative error, nan);
        top-k: (1 - P@k, P@k)."""
        if self.kind in ("set", "having"):
            tp = int((ans & ref).sum())
            n_p, n_r = int(ans.sum()), int(ref.sum())
            return float(n_p + n_r - 2 * tp), (2 * tp / (n_p + n_r) if n_p + n_r else 1.0)
        if self.kind == "count":
            return float(np.mean(np.abs(ans - ref) / np.maximum(ref, 1))), float("nan")
        k = min(self.k, self.G)
        top = np.argsort(-ans, kind="stable")[:k]
        ck = np.sort(ref)[::-1][k - 1]
        p = float((ref[top] >= ck).mean())
        return 1 - p, p
