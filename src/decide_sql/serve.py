# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""`decide-sql serve`: a decider behind the /v1/systemone API, on a laptop or on a GPU machine.

    decide-sql serve                                   # nli-deberta on this machine (CPU or Apple GPU), port 8400
    decide-sql serve --backend nli --model facebook/bart-large-mnli --name nli-bart
    decide-sql serve --backend pplx --model perplexity-ai/pplx-decider-flash-v1.2 --port 8401   # needs CUDA
    decide-sql serve --backend elephant --model baselabs/elephant-1 --port 8402                 # needs CUDA

Endpoints (the System One schema that decision-model servers share, yes/no questions only for the NLI backend):
    POST /v1/systemone        {"model", "state", "questions": {id: {"type": "noul", "instructions"}}}
                              -> {"answers": {id: {"noul": P(yes)}}, "usage": {...}}
    POST /v1/systemone/batch  {"model", "requests": [...]} -> {"responses": [...]}
    GET  /health

Backends:
    nli       a zero-shot NLI cross-encoder (default MoritzLaurer/deberta-v3-large-zeroshot-v2.0, MIT): P(yes) is the
              entailment probability of the question turned into a statement, against contradiction, exactly as
              DecideBench's zero-shot baseline. It is not a decision model; it runs anywhere and is the laptop decider.
    pplx      Perplexity's reference runtime for pplx-decider v1.2 and its Flash sibling (`pplx_decider` package from
              the model repository; CUDA, flash-linear-attention).
    elephant  Base Labs' reference runtime for elephant-1 (`qev` DecisionEngine; CUDA).
The two reference-runtime wrappers follow the model cards; they need a CUDA machine and are not exercised by the tests.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

from aiohttp import web

NLI_MODELS = {"nli-deberta": "MoritzLaurer/deberta-v3-large-zeroshot-v2.0", "nli-bart": "facebook/bart-large-mnli"}

# DecideBench's hypotheses for its predicates, so that live decisions reproduce the recorded ones; any other
# question is turned into a statement by `hypothesis`
HYPOTHESIS = {
    "Answer yes if, according to this vehicle complaint, the vehicle was involved in a fire, and no otherwise.":
        "According to this vehicle complaint, the vehicle was involved in a fire.",
    "Answer yes if, according to this vehicle complaint, the vehicle was involved in a crash, and no otherwise.":
        "According to this vehicle complaint, the vehicle was involved in a crash.",
    "Answer yes if, according to this vehicle complaint, anyone was injured, and no otherwise.":
        "According to this vehicle complaint, anyone was injured.",
    "Answer yes if, according to this vehicle complaint, the vehicle had to be towed, and no otherwise.":
        "According to this vehicle complaint, the vehicle had to be towed.",
    "Answer yes if the critic's review of the movie is positive (fresh), and no otherwise.":
        "The critic's review of the movie is positive (fresh).",
}


def hypothesis(question: str) -> str:
    """'Answer yes if X, and no otherwise.' -> 'X.' (capitalized); a question or phrase is kept as a statement."""
    if question in HYPOTHESIS:
        return HYPOTHESIS[question]
    q = question.strip()
    m = re.match(r"^answer yes if,?\s*(.*?),?\s*and no otherwise\.?$", q, flags=re.I | re.S)
    if m:
        q = m.group(1)
    q = q.rstrip("?.! ")
    return (q[0].upper() + q[1:] + ".") if q else q


def _quiet_torch() -> None:
    """Keep the terminal readable: PyTorch's notes about macOS and deprecated APIs are not ours to act on."""
    import logging
    import warnings
    warnings.filterwarnings("ignore", category=FutureWarning, module="torch")
    logging.getLogger("torch.distributed.elastic.multiprocessing.redirects").setLevel(logging.ERROR)


class NLIBackend:
    def __init__(self, model: str, device: str | None = None, batch: int = 16, maxlen: int = 512):
        _quiet_torch()
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        self.torch = torch
        self.device = device or ("cuda" if torch.cuda.is_available() else
                                 "mps" if torch.backends.mps.is_available() else "cpu")
        self.tok = AutoTokenizer.from_pretrained(model)
        self.mdl = AutoModelForSequenceClassification.from_pretrained(model).to(self.device).eval()
        lab = {v.lower(): k for k, v in self.mdl.config.id2label.items()}
        self.ent = lab["entailment"]
        self.neg = lab.get("contradiction", lab.get("not_entailment"))
        self.batch, self.maxlen = batch, maxlen
        self.model_name = model

    def decide(self, requests: list[dict]) -> list[dict]:
        pairs, where = [], []
        for ri, r in enumerate(requests):
            state = r["state"] if isinstance(r["state"], str) else json.dumps(r["state"])
            for qid, q in r["questions"].items():
                if q.get("type", "noul") != "noul":
                    raise ValueError(f"the NLI backend answers yes/no questions only, not {q.get('type')!r}")
                pairs.append((state, hypothesis(q["instructions"])))
                where.append((ri, qid))
        probs = [0.0] * len(pairs)
        order = sorted(range(len(pairs)), key=lambda i: -len(pairs[i][0]))
        with self.torch.inference_mode():
            for k in range(0, len(order), self.batch):
                sel = order[k:k + self.batch]
                enc = self.tok([pairs[i][0] for i in sel], [pairs[i][1] for i in sel], truncation="only_first",
                               max_length=self.maxlen, padding=True, pad_to_multiple_of=32,
                               return_tensors="pt").to(self.device)
                logits = self.mdl(**enc).logits.float()
                two = self.torch.stack([logits[:, self.neg], logits[:, self.ent]], 1)
                p = self.torch.softmax(two, 1)[:, 1].cpu().numpy()
                for i, x in zip(sel, p):
                    probs[i] = float(x)
        out = [{"answers": {}, "usage": {"input_tokens": 0, "output_tokens": 0, "sequences": 0}} for _ in requests]
        for (ri, qid), p in zip(where, probs):
            out[ri]["answers"][qid] = {"noul": p}
            out[ri]["usage"]["sequences"] += 1
        return out


class PplxBackend:
    """pplx-decider v1.2 (or Flash) through its reference runtime: Decider.from_pretrained(...).decide(requests)."""

    def __init__(self, model: str, device: str = "cuda:0"):
        from pplx_decider import Decider  # shipped in the model repository's source/ folder
        self.dec = Decider.from_pretrained(model, device=device, fast=True, max_length=32768)
        self.dec.warmup()
        self.model_name = model

    def decide(self, requests: list[dict]) -> list[dict]:
        return [r if isinstance(r, dict) else r.model_dump() for r in self.dec.decide(requests)]


class ElephantBackend:
    """elephant-1 through Base Labs' reference runtime: qev.engine.DecisionEngine(...).decide(SystemOneRequest)."""

    def __init__(self, model: str, device: str = "cuda:0"):
        from qev.engine import DecisionEngine, SystemOneRequest
        self.eng, self.Req = DecisionEngine(model, device=device), SystemOneRequest
        self.model_name = model

    def decide(self, requests: list[dict]) -> list[dict]:
        out = []
        for r in requests:
            res = self.eng.decide(self.Req(state=r["state"], questions=r["questions"]))
            out.append(res if isinstance(res, dict) else res.model_dump())
        return out


def make_backend(kind: str, model: str | None, device: str | None):
    if kind == "nli":
        return NLIBackend(NLI_MODELS.get(model or "nli-deberta", model or NLI_MODELS["nli-deberta"]), device)
    if kind == "pplx":
        return PplxBackend(model or "perplexity-ai/pplx-decider-flash-v1.2", device or "cuda:0")
    if kind == "elephant":
        return ElephantBackend(model or "baselabs/elephant-1", device or "cuda:0")
    raise ValueError(f"unknown backend {kind!r}")


def app(backend, name: str) -> web.Application:
    pool = ThreadPoolExecutor(max_workers=1)
    stats = {"served": 0, "decisions": 0, "seconds": 0.0, "started": time.time()}

    async def run(reqs: list[dict]) -> list[dict]:
        t0 = time.time()
        res = await asyncio.get_running_loop().run_in_executor(pool, backend.decide, reqs)
        stats["served"] += len(reqs)
        stats["decisions"] += sum(len(r.get("questions", {})) for r in reqs)
        stats["seconds"] += time.time() - t0
        for x in res:
            x.setdefault("model", name)
        return res

    async def one(request: web.Request):
        try:
            b = await request.json()
            return web.json_response((await run([b]))[0])
        except (ValueError, KeyError, TypeError) as e:
            return web.json_response({"error": str(e)}, status=400)

    async def batch(request: web.Request):
        try:
            b = await request.json()
            return web.json_response({"responses": await run(b["requests"])})
        except (ValueError, KeyError, TypeError) as e:
            return web.json_response({"error": str(e)}, status=400)

    async def health(_):
        dps = stats["decisions"] / stats["seconds"] if stats["seconds"] else None
        return web.json_response({"status": "ok", "model": name, "runtime": getattr(backend, "model_name", ""),
                                  "device": getattr(backend, "device", ""), **stats, "decisions_per_s": dps})

    w = web.Application(client_max_size=32 * 1024 * 1024)
    w.add_routes([web.post("/v1/systemone", one), web.post("/v1/systemone/batch", batch), web.get("/health", health)])
    return w


def main(args) -> None:
    t0 = time.time()
    tag = "live: " if getattr(args, "quiet_start", False) else ""
    print(f"{tag}loading the {args.backend} decider (the first start downloads its weights) ...", flush=True)
    try:
        backend = make_backend(args.backend, args.model, args.device)
    except KeyboardInterrupt:
        return
    name = args.name or (args.model if args.model and args.backend != "nli" else
                         (args.model or "nli-deberta") if args.backend == "nli" else args.backend)
    print(f"{tag}{name} ({getattr(backend, 'model_name', '')} on {getattr(backend, 'device', '') or 'cuda'}) ready in "
          f"{time.time() - t0:.0f}s at http://{args.host}:{args.port}/v1/systemone", flush=True)
    try:
        web.run_app(app(backend, name), host=args.host, port=args.port, print=None)
    except OSError as e:
        raise SystemExit(f"decide-sql serve: cannot listen on {args.host}:{args.port} ({e.strerror}); "
                         "is another decider running there? Use --port") from None
