# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""Calibration of a decider's probabilities from a few labels: Platt maps, the stratified label draw, ECE.

The Platt map is DecideBench's (scikit-learn's LogisticRegression with C = 1 on logit p, weighted), solved here by
Newton's method so the package needs no scikit-learn: it minimizes sum_i w_i * logloss_i + a^2 / 2 over (a, b),
with the penalty on the slope only.
"""

from __future__ import annotations

import numpy as np

from .util import logit, sigmoid


def platt(p, y, w=None, iters: int = 100) -> tuple[float, float]:
    """(a, b) of q = sigmoid(a * logit(p) + b), fit on labels y (0/1) with weights w."""
    x = logit(p)
    y = np.asarray(y, float)
    w = np.ones(len(y)) if w is None else np.asarray(w, float)
    if len(y) == 0 or y.min() == y.max():
        raise ValueError("the labels have one class only; label at least one yes and one no")
    def f(a, b):
        z = a * x + b
        # sum w * logloss, stably: log(1 + e^z) - y z
        return float(np.dot(w, np.logaddexp(0, z) - y * z) + 0.5 * a * a)

    a, b = 0.0, float(np.log((np.dot(w, y) + 0.5) / (np.dot(w, 1 - y) + 0.5)))
    fa = f(a, b)
    for _ in range(iters):
        q = sigmoid(a * x + b)
        r = w * (q - y)
        g = np.array([np.dot(r, x) + a, r.sum()])
        s = w * q * (1 - q)
        H = np.array([[np.dot(s, x * x) + 1.0, np.dot(s, x)], [np.dot(s, x), s.sum() + 1e-9]])
        try:
            step = np.linalg.solve(H, g)
        except np.linalg.LinAlgError:
            step = g / (np.abs(np.diag(H)) + 1.0)
        t = 1.0
        while t > 1e-8:          # backtracking line search: Newton steps overshoot with large weights
            na, nb = a - t * step[0], b - t * step[1]
            fn = f(na, nb)
            if fn <= fa - 1e-4 * t * float(np.dot(g, step)):
                break
            t *= 0.5
        if t <= 1e-8:
            break
        a, b, conv = na, nb, abs(fa - fn) < 1e-12 * max(1.0, abs(fa))
        fa = fn
        if conv or np.abs(t * step).max() < 1e-10:
            break
    return float(a), float(b)


def apply_map(m: tuple[float, float] | None, p):
    p = np.asarray(p, float)
    return p if m is None else sigmoid(m[0] * logit(p) + m[1])


def stratified_sample(p, n: int, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Indices of n labeled items and their inverse-inclusion weights: equal draws from five quantile strata of p,
    so that the positives of rare predicates are seen."""
    p = np.asarray(p, float)
    strata = np.array_split(np.argsort(p, kind="stable"), 5)
    per = max(1, n // 5)
    idx, w = [], []
    for s in strata:
        take = rng.choice(s, size=min(per, len(s)), replace=False)
        idx.append(take)
        w.append(np.full(len(take), len(s) / max(1, len(take))))
    return np.concatenate(idx), np.concatenate(w)


def ece(p, y, bins: int = 15, w=None) -> float:
    """Expected calibration error with equal-mass bins."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    if len(p) == 0:
        return float("nan")
    w = np.ones_like(p) if w is None else np.asarray(w, float)
    order = np.argsort(p, kind="stable")
    p, y, w = p[order], y[order], w[order]
    cw = np.cumsum(w)
    edges = np.searchsorted(cw, np.linspace(0, cw[-1], bins + 1)[1:-1])
    total = 0.0
    for part in np.split(np.arange(len(p)), edges):
        if len(part):
            wp = w[part]
            total += wp.sum() * abs(np.average(p[part], weights=wp) - np.average(y[part], weights=wp))
    return float(total / w.sum())


def reliability(p, y, bins: int = 10) -> dict:
    """Points of a reliability diagram (mean prediction against the share that is yes, in equal-mass bins)."""
    p, y = np.asarray(p, float), np.asarray(y, float)
    order = np.argsort(p, kind="stable")
    pts = [{"pred": float(p[c].mean()), "obs": float(y[c].mean()), "n": int(len(c))}
           for c in np.array_split(order, bins) if len(c)]
    return {"points": pts, "ece": ece(p, y, bins=bins)}


def auroc(p, y) -> float:
    p, y = np.asarray(p, float), np.asarray(y, int)
    pos, neg = y.sum(), len(y) - y.sum()
    if pos == 0 or neg == 0:
        return float("nan")
    order = np.argsort(p, kind="mergesort")
    ranks = np.empty(len(p))
    ranks[order] = np.arange(1, len(p) + 1)
    # average ranks of ties
    sp = p[order]
    i = 0
    while i < len(sp):
        j = i
        while j + 1 < len(sp) and sp[j + 1] == sp[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = (i + j + 2) / 2
        i = j + 1
    return float((ranks[y == 1].sum() - pos * (pos + 1) / 2) / (pos * neg))
