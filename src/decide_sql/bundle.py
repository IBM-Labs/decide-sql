# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""Reading the shipped data bundle: questions, deciders, recorded decisions, references, query instances, and the
DecideBench leaderboard. Everything is cached per process."""

from __future__ import annotations

import json
from functools import cache

import duckdb
import numpy as np
import pandas as pd

from . import datasets
from .lineage import Instance
from .util import bundle_dir, h

DOMAINS = ["vehicles", "movies", "products"]
ITEMS_SQL = {
    "vehicles": "SELECT c.cid AS item_id, c.narrative AS text FROM complaint c JOIN tier_s USING (vid) ORDER BY 1",
    "movies": "SELECT r.rid AS item_id, r.text FROM review r JOIN tier_s USING (mid) ORDER BY 1",
    "products": "SELECT r.rid AS item_id, r.text FROM review r JOIN tier_s USING (pid) ORDER BY 1",
}
COMPONENTS = {"brakes": "SERVICE BRAKES", "airbags": "AIR BAGS", "steering": "STEERING"}


@cache
def manifest() -> dict:
    return json.loads((bundle_dir() / "bundle.json").read_text())


@cache
def questions() -> dict[str, dict[str, str]]:
    return json.loads((bundle_dir() / "questions.json").read_text())


@cache
def deciders() -> dict[str, dict]:
    return json.loads((bundle_dir() / "deciders.json").read_text())


@cache
def decisions(domain: str) -> pd.DataFrame:
    return pd.read_parquet(bundle_dir() / "decisions" / f"{domain}.parquet")


@cache
def references(domain: str) -> pd.DataFrame:
    return pd.read_parquet(bundle_dir() / "references" / f"{domain}.parquet")


@cache
def instances(domain: str) -> list[Instance]:
    p = bundle_dir() / "instances" / f"{domain}.jsonl"
    return [Instance.from_record(json.loads(x)) for x in p.read_text().splitlines() if x.strip()]


@cache
def leaderboard() -> pd.DataFrame:
    return pd.read_csv(bundle_dir() / "study" / "leaderboard.csv")


@cache
def cost() -> pd.DataFrame:
    return pd.read_csv(bundle_dir() / "study" / "cost.csv")


@cache
def items(domain: str) -> pd.DataFrame:
    """The domain's tier-S texts: item_id, text, ih (the store key)."""
    con = duckdb.connect(str(datasets.ensure(domain)), read_only=True)
    it = con.execute(ITEMS_SQL[domain]).df()
    con.close()
    it["item_id"] = it.item_id.astype(np.int64)
    it["ih"] = it.text.map(h)
    return it


@cache
def data_labels(domain: str) -> dict[str, np.ndarray]:
    """The labels that came with the data (complaint form, critic verdict, star rating), per atom, aligned with
    items(domain)."""
    con = duckdb.connect(str(datasets.ensure(domain)), read_only=True)
    ids = items(domain)[["item_id"]]
    con.register("ids", ids)
    out = {}
    if domain == "vehicles":
        g = con.execute("""SELECT i.item_id, g_fire, g_crash, g_injury, g_towed, g_police, g_medical
                           FROM ids i JOIN complaint c ON c.cid = i.item_id ORDER BY i.item_id""").df()
        for a in ["fire", "crash", "injury", "towed", "police", "medical"]:
            out[a] = g[f"g_{a}"].astype(int).values
        for a, comp in COMPONENTS.items():
            s = set(con.execute("SELECT cid FROM complaint_component WHERE component = ?", [comp]).df().cid)
            out[a] = np.array([int(i in s) for i in g.item_id], int)
    else:
        cols = ["g_positive"] + (["g_negative"] if domain == "products" else [])
        g = con.execute(f"""SELECT i.item_id, {', '.join(cols)} FROM ids i JOIN review r ON r.rid = i.item_id
                            ORDER BY i.item_id""").df()
        for c in cols:
            out[c[2:]] = g[c].astype(int).values
    con.close()
    return out


@cache
def recorded(domain: str, decider: str) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """A decider's recorded decisions on the domain's items, per atom: (P(yes) with NaN where missing or refused,
    answer code: 1 yes, 0 no, -1 unparsed, -2 refused, -9 not recorded)."""
    d = decisions(domain)
    d = d[d.decider == decider]
    it = items(domain)
    pos = pd.Series(np.arange(len(it)), index=it.item_id.values)
    out = {}
    for a, g in d.groupby("atom"):
        p = np.full(len(it), np.nan)
        ans = np.full(len(it), -9, np.int8)
        k = pos.reindex(g.item_id.values).values
        ok = ~np.isnan(k.astype(float))
        k = k[ok].astype(int)
        p[k] = g.p.values[ok]
        ans[k] = g.answer.values[ok]
        out[a] = (p, ans)
    return out


@cache
def text_reference(domain: str) -> pd.DataFrame:
    """The text reference aligned with items(domain): one row per (item, atom)."""
    t = references(domain)
    it = items(domain)[["item_id"]].reset_index().rename(columns={"index": "pos"})
    return t.merge(it, on="item_id")


def reference_values(domain: str, ref: str, atom: str) -> np.ndarray | None:
    """0/1 per item under a reference: data (the data's own labels), text (what the text says, strict), lenient
    (ambiguous counts as yes), text_no_openai, text_no_google (leave one reader's vendor out)."""
    n = len(items(domain))
    if ref == "data":
        return data_labels(domain).get(atom)
    col = {"text": "value", "lenient": "value_lenient", "text_no_openai": "lfo_openai_value",
           "text_no_google": "lfo_google_value"}[ref]
    t = text_reference(domain)
    t = t[t.atom == atom]
    if t.empty:
        return None
    v = np.full(n, np.nan)
    v[t.pos.values] = t[col].values
    return v
