# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""The decision store: every decision a decider made, keyed by the decider's name, the question and a hash of the text.

A decision the store has, from the same query, a later query or a later session, is read from it instead of asking
the decider again. Each decider has its own folder of Parquet shards (qh, question, ih, p); new decisions are written
as a new shard on flush, under a name no other writer uses, and appear in the folder only once complete.

The key does not include the model's revision, the prompt, packing or the endpoint: a configuration that changes them
under the same decider name reuses the old decisions, so give it a new name (or another $DECIDE_SQL_HOME).

Concurrency: within one process, a Store is shared and locked. Several processes may write to one folder without losing
decisions, but they do not see each other's new decisions until they load the store again, so two of them may ask the
decider for the same decision. forget() and clear() rewrite or delete shards and must not run while another process
writes to the same decider's folder.
"""

from __future__ import annotations

import os
import secrets
import threading
import time
from pathlib import Path

import pandas as pd

from .util import h, home_dir, safe_name


class Store:
    """Recorded decisions of one decider: question hash -> {text hash -> p}."""

    def __init__(self, decider: str, root: Path | None = None):
        self.decider = decider
        self.dir = (root or home_dir() / "store") / safe_name(decider)
        self.data: dict[str, dict[str, float]] = {}
        self.questions: dict[str, str] = {}
        for f in sorted(self.dir.glob("shard-*.parquet")):       # no folder yet: nothing recorded live
            self._absorb(pd.read_parquet(f))
        self.new: list[dict] = []
        self.lock = threading.Lock()

    def _absorb(self, d: pd.DataFrame) -> None:
        for qh, g in d.groupby("qh"):
            self.data.setdefault(qh, {}).update(zip(g.ih, g.p.astype(float)))
            self.questions[qh] = g.question.iloc[0]

    def get(self, question: str) -> dict[str, float]:
        return self.data.setdefault(h(question), {})

    def has(self, question: str, ih: str) -> bool:
        return ih in self.data.get(h(question), {})

    def put(self, question: str, ihs: list[str], ps: list) -> int:
        qh = h(question)
        n = 0
        with self.lock:
            self.questions[qh] = question
            d = self.data.setdefault(qh, {})
            for i, p in zip(ihs, ps):
                if p is None:
                    continue
                d[i] = float(p)
                self.new.append({"qh": qh, "question": question, "ih": i, "p": float(p)})
                n += 1
        return n

    def flush(self) -> int:
        with self.lock:
            if not self.new:
                return 0
            self.dir.mkdir(parents=True, exist_ok=True)
            # a name no other writer picks (time, process, random), sorting after the shards written before it
            name = f"shard-{time.time_ns():020d}-{os.getpid()}-{secrets.token_hex(4)}.parquet"
            _write(pd.DataFrame(self.new), self.dir / name)
            k, self.new = len(self.new), []
            return k

    def forget(self, question: str) -> int:
        """Drop every decision for a question (memory and shards), e.g. to show a live run again."""
        qh = h(question)
        with self.lock:
            n = len(self.data.pop(qh, {}))
            self.questions.pop(qh, None)
            self.new = [r for r in self.new if r["qh"] != qh]
            for f in sorted(self.dir.glob("shard-*.parquet")):
                d = pd.read_parquet(f)
                if (d.qh == qh).any():
                    d = d[d.qh != qh]
                    if len(d):
                        _write(d, f)
                    else:
                        f.unlink()
        return n

    def size(self) -> int:
        return sum(len(d) for d in self.data.values())

    def clear(self) -> None:
        with self.lock:
            for f in self.dir.glob("shard-*.parquet"):
                f.unlink()
            self.data, self.questions, self.new = {}, {}, []


def _write(d: pd.DataFrame, path: Path) -> None:
    """Write a shard under a temporary name and rename it into place, so that readers never see half a shard."""
    tmp = path.with_name(f".tmp-{path.name}-{secrets.token_hex(4)}")
    d.to_parquet(tmp, index=False)
    os.replace(tmp, path)
