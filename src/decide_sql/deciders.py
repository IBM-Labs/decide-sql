# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""Deciders: where a decision's probability comes from.

Every decider has a decision store (its recorded and new decisions) and, optionally, a live backend that answers the
decisions the store does not have:

    SystemOneBackend   a decision model behind POST /v1/systemone (and /v1/systemone/batch): `decide-sql serve` on a
                       GPU machine or a laptop, or any other server that implements the API
    OpenAIBackend      an LLM behind an OpenAI-compatible chat endpoint, prompted to answer and state its confidence,
                       as in DecideBench; the confidence becomes P(yes)

Which deciders have a live backend is configured in TOML files, passed with --config or $DECIDE_SQL_CONFIG (several
separated by commas): a path, the name of a shipped configuration (configs/local.toml, configs/gpu-server.toml), or the
name of one of your own in $DECIDE_SQL_HOME/configs/ (~/.cache/decide-sql/configs/ by default):

    [deciders.pplx-decider]
    url = "http://my-gpu-server:8401"
    model = "pplx-decider-v1.2"
    batch = true          # the server has /v1/systemone/batch
    chunk = 8             # requests per batch call
    concurrency = 3
"""

from __future__ import annotations

import asyncio
import os
import random
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import aiohttp

from .util import home_dir, package_root

if sys.version_info >= (3, 11):
    import tomllib
else:                       # Python 3.10
    import tomli as tomllib

SYSTEM = ("You decide a yes/no question about a text. End your reply with exactly two lines:\n"
          "FINAL: YES or FINAL: NO\n"
          "CONFIDENCE: how sure you are of that answer, from 50 (a guess) to 100 (certain)")


def parse_llm(reply: str) -> float | None:
    """P(yes) from an LLM's FINAL / CONFIDENCE lines: the stated confidence (50 to 100) of a yes, or one minus it."""
    m = re.findall(r"FINAL:\s*\**\s*(YES|NO)", reply, flags=re.I)
    if not m:
        return None
    ans = int(m[-1].upper() == "YES")
    c = re.findall(r"CONFIDENCE:\s*\**\s*([0-9]+(?:\.[0-9]+)?)", reply, flags=re.I)
    sure = min(100.0, max(50.0, float(c[-1]))) / 100 if c else 0.75
    return sure if ans == 1 else 1 - sure


class BackendError(RuntimeError):
    pass


@dataclass
class SystemOneBackend:
    url: str
    model: str
    batch: bool = True
    chunk: int = 8
    concurrency: int = 2
    timeout: float = 600.0
    retries: int = 3
    api_key_env: str | None = None
    kind: str = "systemone"

    def _headers(self) -> dict:
        key = os.environ.get(self.api_key_env) if self.api_key_env else None
        return {"Authorization": f"Bearer {key}"} if key else {}

    async def _post(self, s: aiohttp.ClientSession, sem: asyncio.Semaphore, path: str, body: dict) -> dict:
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                async with sem:
                    async with s.post(self.url.rstrip("/") + path, json=body, headers=self._headers()) as r:
                        data = await r.json(content_type=None)
                        if r.status == 200:
                            return data
                        if r.status in (400, 404, 413):
                            raise BackendError(f"HTTP {r.status}: {str(data)[:300]}")
                        last = BackendError(f"HTTP {r.status}: {str(data)[:300]}")
            except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                last = e
            await asyncio.sleep(min(30.0, 2.0 ** attempt + random.random()))
        raise BackendError(f"{self.url}: failed after {self.retries + 1} attempts: {last}")

    async def requests(self, reqs: list[dict], progress=None) -> list[dict | Exception]:
        """Answer /v1/systemone requests ({state, questions}) in order; a failed slot holds its exception."""
        sem = asyncio.Semaphore(self.concurrency)
        done = 0
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self.timeout)) as s:
            async def batch(part: list[dict]) -> list:
                nonlocal done
                try:
                    data = await self._post(s, sem, "/v1/systemone/batch", {"model": self.model, "requests": part})
                    out = list(data["responses"])
                except BackendError as e:
                    if len(part) == 1:
                        out = [e]
                    else:
                        mid = len(part) // 2
                        a, b = await asyncio.gather(batch(part[:mid]), batch(part[mid:]))
                        return a + b
                done += len(part)
                if progress:
                    progress(done)
                return out

            async def one(r: dict):
                nonlocal done
                try:
                    out = await self._post(s, sem, "/v1/systemone", {"model": self.model, **r})
                except BackendError as e:
                    out = e
                done += 1
                if progress:
                    progress(done)
                return out

            if self.batch:
                n = max(1, self.chunk)
                parts = await asyncio.gather(*[batch(reqs[i:i + n]) for i in range(0, len(reqs), n)])
                return [x for p in parts for x in p]
            return list(await asyncio.gather(*[one(r) for r in reqs]))

    async def decide(self, items: list[tuple[str, list[str]]], progress=None) -> list[dict[str, float | None]]:
        """items: (text, questions) pairs; all questions of a text go in one request (packing). Returns, per item,
        question -> P(yes)."""
        reqs = [{"state": t, "questions": {f"q{k}": {"type": "noul", "instructions": q} for k, q in enumerate(qs)}}
                for t, qs in items]
        res = await self.requests(reqs, progress)
        out = []
        for (_, qs), r in zip(items, res):
            ans = {} if isinstance(r, Exception) else r.get("answers", {})
            out.append({q: (float(ans[f"q{k}"]["noul"]) if f"q{k}" in ans and "noul" in ans[f"q{k}"] else None)
                        for k, q in enumerate(qs)})
        return out

    async def health(self) -> dict:
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=4)) as s:
                async with s.get(self.url.rstrip("/") + "/health", headers=self._headers()) as r:
                    d = await r.json(content_type=None)
                    return {"ok": r.status == 200, "detail": d}
        except Exception as e:     # unreachable: the demo falls back to recorded decisions
            return {"ok": False, "detail": str(e)[:200]}


@dataclass
class OpenAIBackend:
    url: str
    model: str
    concurrency: int = 16
    api_key_env: str = "OPENAI_API_KEY"
    timeout: float = 600.0
    kind: str = "openai"

    async def decide(self, items: list[tuple[str, list[str]]], progress=None) -> list[dict[str, float | None]]:
        sem = asyncio.Semaphore(self.concurrency)
        hdr = {"Authorization": "Bearer " + os.environ.get(self.api_key_env, "")}
        done = 0

        async def one(s, text, q):
            nonlocal done
            body = {"model": self.model, "temperature": 0, "max_tokens": 2000,
                    "messages": [{"role": "system", "content": SYSTEM},
                                 {"role": "user", "content": f"Question: {q}\n\nText:\n{text}"}]}
            p = None
            async with sem:
                for attempt in range(4):
                    try:
                        async with s.post(self.url.rstrip("/") + "/v1/chat/completions", json=body, headers=hdr) as r:
                            d = await r.json(content_type=None)
                        p = parse_llm(d["choices"][0]["message"].get("content") or "")
                        if p is not None:
                            break
                    except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError):
                        pass
                    await asyncio.sleep(min(30, 2 ** attempt))
            done += 1
            if progress:
                progress(done)
            return p

        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self.timeout)) as s:
            out = []
            for text, qs in items:
                ps = await asyncio.gather(*(one(s, text, q) for q in qs))
                out.append(dict(zip(qs, ps)))
            return out

    async def health(self) -> dict:
        hdr = {"Authorization": "Bearer " + os.environ.get(self.api_key_env, "")}
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=4)) as s:
                async with s.get(self.url.rstrip("/") + "/v1/models", headers=hdr) as r:
                    return {"ok": r.status == 200, "detail": r.status}
        except Exception as e:
            return {"ok": False, "detail": str(e)[:200]}


@dataclass
class Registry:
    """Live backends by decider name, from one or more TOML files."""
    backends: dict = field(default_factory=dict)
    sources: list = field(default_factory=list)

    @classmethod
    def load(cls, paths: list[str | Path] | None = None) -> Registry:
        if paths is None:
            env = os.environ.get("DECIDE_SQL_CONFIG", "")
            paths = [p for p in env.split(",") if p]
        reg = cls()
        for p in paths:
            reg.add_file(resolve_config(p))
        return reg

    def add_file(self, path: Path) -> None:
        cfg = tomllib.loads(path.read_text())
        for name, spec in cfg.get("deciders", {}).items():
            spec = dict(spec)
            kind = spec.pop("type", "systemone")
            self.backends[name] = (OpenAIBackend if kind == "openai" else SystemOneBackend)(**spec)
        self.sources.append(str(path))

    def get(self, name: str):
        return self.backends.get(name)


def resolve_config(p: str | Path) -> Path:
    """A path; else the name of one of your own configurations ($DECIDE_SQL_HOME/configs/<name>.toml), which keeps
    private endpoints out of the repository; else the name of a shipped one (local, gpu-server)."""
    p = Path(p).expanduser()
    if p.exists():
        return p
    name = f"{p.name.removesuffix('.toml')}.toml"
    for folder in (home_dir() / "configs", package_root() / "configs"):
        if (folder / name).exists():
            return folder / name
    raise FileNotFoundError(f"no decider configuration {p} (looked in {home_dir() / 'configs'} and the shipped ones)")
