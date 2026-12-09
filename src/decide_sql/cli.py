# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""The decide-sql command.

    decide-sql demo [--live] [--open] [--port 8765]         the web interface (http://localhost:8765)
    decide-sql serve [--backend nli|pplx|elephant]          a decider behind /v1/systemone (default: the laptop decider)
    decide-sql data status | fetch movies|products|all      the datasets
    decide-sql sql "SELECT ..." [--database vehicles|PATH] [--decider pplx-decider]
    decide-sql explain "SELECT ..."                         the decisions a query needs, and how many are stored
    decide-sql parity [--decider nli-deberta]               live decisions against the recorded ones
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from . import __version__

LOCAL_URL = "http://127.0.0.1:8400"


def _configs(s: str | None) -> list[str]:
    return [x for x in (s or "").split(",") if x and x != "none"]


def _default_configs(a) -> list[str]:
    """--config, else $DECIDE_SQL_CONFIG, else the laptop decider (offline until `decide-sql serve` runs)."""
    if a.config is not None:
        return _configs(a.config)
    if os.environ.get("DECIDE_SQL_CONFIG") is not None:
        return _configs(os.environ["DECIDE_SQL_CONFIG"])
    return ["local"]


def cmd_demo(a) -> None:
    from .demo.server import main as demo_main
    configs = _default_configs(a)
    child = None
    if a.live:
        if "local" not in configs:
            configs.append("local")
        child = start_local_decider()
    try:
        demo_main(a, configs, starting=frozenset({"nli-deberta"}) if child is not None else frozenset())
    finally:
        if child is not None:
            child.terminate()
            try:
                child.wait(10)
            except Exception:       # noqa: BLE001
                child.kill()


def start_local_decider(url: str = LOCAL_URL):
    """`decide-sql serve` in a child process, unless a decider already answers at `url` (the address of the shipped
    `local` configuration). Returns the process, or None."""
    import subprocess
    import urllib.request
    from urllib.parse import urlsplit
    try:
        with urllib.request.urlopen(url + "/health", timeout=2):
            print(f"live: a decider already answers at {url}", flush=True)
            return None
    except Exception:               # noqa: BLE001  (nothing there: start one)
        pass
    if not _has_local_extras():
        print("live: the laptop decider needs PyTorch and Transformers, which are not installed:\n"
              f"        {_pip_hint('local')}\n"
              "      continuing with recorded decisions only", flush=True)
        return None
    print(f"live: starting the laptop decider at {url} (the first start downloads its model, 1.7 GB)", flush=True)
    u = urlsplit(url)
    return subprocess.Popen([sys.executable, "-m", "decide_sql.cli", "serve", "--quiet-start",
                             "--host", u.hostname or "127.0.0.1", "--port", str(u.port or 8400)])


def _has_local_extras() -> bool:
    import importlib.util
    return all(importlib.util.find_spec(m) is not None for m in ("torch", "transformers"))


def _pip_hint(extra: str) -> str:
    from .util import repo_root
    hint = f'pip install -e ".[{extra}]"'
    return hint if repo_root() is not None else f"{hint} (in your decide-sql checkout)"


def cmd_serve(a) -> None:
    if a.backend == "nli" and not _has_local_extras():
        sys.exit(f"decide-sql serve: the laptop decider needs PyTorch and Transformers:\n    {_pip_hint('local')}")
    from .serve import main as serve_main
    serve_main(a)


def cmd_data(a) -> None:
    from . import bundle, datasets
    if a.action == "status":
        print(f"datasets in {datasets.db_path('vehicles').parent}")
        for d in bundle.DOMAINS:
            m = bundle.manifest()["domains"][d]
            if datasets.available(d):
                state = "ready"
            elif m["shipped"]:
                state = "ready (built from the repository on first use)"
            else:
                state = f"not downloaded: decide-sql data fetch {d}"
            print(f"  {d:9s} {m['items']:6,} texts  {state}")
        return
    names = a.domains or []
    if a.action == "build" and not names:
        names = ["vehicles"]
    if "all" in names:
        names = [d for d in bundle.DOMAINS if d != "vehicles"]
    if not names:
        sys.exit("decide-sql data fetch: name a dataset (movies, products or all)")
    for d in names:
        if d not in bundle.DOMAINS:
            sys.exit(f"decide-sql data: unknown dataset {d!r} (vehicles, movies, products)")
        src = Path(a.source).expanduser() if a.source else None
        print(datasets.fetch(d, src))


def cmd_sql(a, explain: bool = False) -> None:
    from .deciders import Registry
    from .engine import DecideSQL
    db = DecideSQL(a.domain, decider=a.decider, registry=Registry.load(_default_configs(a)))
    try:
        if explain:
            import json
            print(json.dumps(db.explain(a.query), indent=1))
            return
        t0 = time.time()
        df = db.df(a.query)
        import pandas as pd
        with pd.option_context("display.max_rows", 40, "display.width", 160):
            print(df)
        print(f"{len(df)} rows in {time.time() - t0:.2f}s; live decisions {db.calls}, missing {db.missing}")
    finally:
        db.close()


def cmd_parity(a) -> None:
    """Ask the live decider for a sample of recorded decisions and compare."""
    import asyncio

    import numpy as np

    from . import bundle
    from .deciders import Registry
    reg = Registry.load(_default_configs(a))
    be = reg.get(a.decider)
    if be is None:
        sys.exit(f"no live endpoint for {a.decider} in {reg.sources}")
    it = bundle.items(a.domain)
    rec = bundle.recorded(a.domain, a.decider)
    if not rec:
        sys.exit(f"{a.decider} has no recorded decisions on {a.domain} to compare with")
    qs = bundle.questions()[a.domain]
    rng = np.random.default_rng(0)
    for atom, (p, _) in rec.items():
        if atom not in qs:
            continue
        idx = rng.choice(np.flatnonzero(~np.isnan(p)), size=min(a.n, int((~np.isnan(p)).sum())), replace=False)
        t0 = time.time()
        res = asyncio.run(be.decide([(it.text.values[i], [qs[atom]]) for i in idx]))
        live = np.array([r.get(qs[atom], np.nan) for r in res], float)
        d = np.abs(live - p[idx])
        print(f"{atom:9s} n={len(idx)}  max |dp| {np.nanmax(d):.4f}  mean |dp| {np.nanmean(d):.5f}  "
              f"same answer {np.mean((live >= 0.5) == (p[idx] >= 0.5)):.3f}  {time.time() - t0:.1f}s")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="decide-sql", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--version", action="version", version=f"decide-sql {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    p = sub.add_parser("demo", help="the web interface")
    p.add_argument("--live", action="store_true",
                   help="also start the laptop decider (decide-sql serve), for predicates without recorded decisions")
    p.add_argument("--open", action="store_true", help="open the interface in the browser")
    p.add_argument("--config", default=None,
                   help="live deciders: configuration names or TOML paths, e.g. local,gpu-server (default: local; "
                        "none turns them off)")
    p.add_argument("--host", default="127.0.0.1",
                   help="the address the full interface listens on; it runs any SQL, so keep it on this machine "
                        "(0.0.0.0 only inside a container or on a trusted network) (default: %(default)s)")
    p.add_argument("--port", type=int, default=8765, help="(default: %(default)s)")
    p.add_argument("--visitor-port", type=int, default=None, metavar="PORT",
                   help="also serve the vote and the tally, and nothing else, on this port for other devices "
                        "(default: off)")
    p.add_argument("--visitor-host", default="0.0.0.0", metavar="HOST",
                   help="the address of the visitor listener (default: %(default)s)")
    p.add_argument("--vote-url", default=None, metavar="URL",
                   help="the address phones open to vote, shown as the tally's QR code (default: this machine's "
                        "address on the visitor port; set it when the server runs in a container)")
    p.add_argument("--domains", nargs="+", default=None, metavar="DATASET", help="load only these datasets")

    p = sub.add_parser("serve", help="a decider behind /v1/systemone")
    p.add_argument("--backend", default="nli", choices=["nli", "pplx", "elephant"],
                   help="nli: the laptop decider; pplx, elephant: the decision models' reference runtimes, on CUDA "
                        "(default: %(default)s)")
    p.add_argument("--model", default=None,
                   help="the model to load (default: nli-deberta, perplexity-ai/pplx-decider-flash-v1.2 or "
                        "baselabs/elephant-1)")
    p.add_argument("--name", default=None, help="the decider name in responses (default: from the model)")
    p.add_argument("--device", default=None, help="cpu, cuda or mps (default: the fastest available)")
    p.add_argument("--host", default="127.0.0.1", help="(default: %(default)s)")
    p.add_argument("--port", type=int, default=8400, help="(default: %(default)s)")
    p.add_argument("--quiet-start", action="store_true", help=argparse.SUPPRESS)

    p = sub.add_parser("data", help="the datasets: status, fetch, build")
    p.add_argument("action", choices=["status", "build", "fetch"],
                   help="status: which datasets are ready; fetch: download and build a dataset; build: rebuild "
                        "Vehicles from the repository")
    p.add_argument("domains", nargs="*", metavar="DATASET", help="movies, products or all")
    p.add_argument("--source", default=None, metavar="FILE", help="build from a local copy of the source file")

    for name, text in [("sql", "run a query"), ("explain", "the decisions a query needs")]:
        p = sub.add_parser(name, help=text)
        p.add_argument("query")
        p.add_argument("--database", "--domain", dest="domain", default="vehicles", metavar="DATABASE",
                       help="a dataset (vehicles, movies, products) or the path of a DuckDB database "
                            "(default: %(default)s)")
        p.add_argument("--decider", default="pplx-decider", help="(default: %(default)s)")
        p.add_argument("--config", default=None, help="live deciders (default: local; none turns them off)")

    p = sub.add_parser("parity", help="live decisions against recorded ones")
    p.add_argument("--decider", default="nli-deberta", help="(default: %(default)s)")
    p.add_argument("--domain", default="vehicles", metavar="DATASET", help="(default: %(default)s)")
    p.add_argument("--n", type=int, default=100, help="decisions per predicate (default: %(default)s)")
    p.add_argument("--config", default=None, help="live deciders (default: local; none turns them off)")

    a = ap.parse_args(argv)
    try:
        {"demo": cmd_demo, "serve": cmd_serve, "data": cmd_data, "sql": cmd_sql, "parity": cmd_parity,
         "explain": lambda a: cmd_sql(a, explain=True)}[a.cmd](a)
    except KeyboardInterrupt:
        pass
    except (FileNotFoundError, ValueError) as e:
        sys.exit(f"decide-sql {a.cmd}: {e}")


if __name__ == "__main__":
    main()
