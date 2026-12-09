# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""The demo's web server: `decide-sql demo`, then open http://localhost:8765.

    /            the interface (four views); /?tour=main plays the guided tour
    /vote        the "who is right?" vote on a phone
    /tally       the votes so far, with a QR code that opens /vote
    /api/...     the JSON API the pages use (errors are {"error": message} with status 400)

The interface runs any SQL it is given and can call live deciders and delete stored decisions, so it listens on this
machine only by default. For an audience that votes from their phones, `--visitor-port` adds a second listener with a
separate application that serves only /vote, /tally, their static files and the three voting calls.
"""

from __future__ import annotations

import asyncio
import os
import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from aiohttp import web

from ..util import jsonable
from .app import App

STATIC = Path(__file__).resolve().parent / "static"


# what the visitor listener serves: the voting pages, the files they load, and the voting calls
VISITOR_STATIC = ("favicon.svg", "app.css", "icons.js", "vendor/carbon.css", "vendor/qrcode.mjs", "vendor/fonts/")


def build(app: App, visitor: bool = False) -> web.Application:
    """The full interface, or (visitor) the voting pages alone, as its own application with its own routes."""
    db_pool = ThreadPoolExecutor(max_workers=1)     # DuckDB connections and numpy state: one request at a time
    light = ThreadPoolExecutor(max_workers=4)       # votes, jobs, health: never wait behind a query

    async def call(pool, fn, *args):
        try:
            res = await asyncio.get_running_loop().run_in_executor(pool, fn, *args)
            return web.json_response(jsonable(res))
        except Exception as e:      # noqa: BLE001  (the message is shown in the interface)
            msg = str(e)
            if isinstance(e, KeyError):
                msg = f"unknown {msg}"
            return web.json_response({"error": msg[:800]}, status=400)

    def page(name):
        async def handler(_):
            return web.FileResponse(STATIC / name, headers={"Cache-Control": "no-cache"})
        return handler

    async def body(r):
        return await r.json() if r.can_read_body else {}

    async def meta(_):
        return await call(db_pool, app.meta)

    async def health(r):
        return await call(light, app.health, float(r.query.get("max_age", 0)))

    async def explain(r):
        b = await body(r)
        return await call(db_pool, app.explain, b["domain"], b["decider"], b["sql"])

    async def run(r):
        b = await body(r)
        return await call(db_pool, app.run, b["domain"], b["decider"], b["sql"], bool(b.get("pack", True)))

    async def forget(r):
        b = await body(r)
        return await call(db_pool, app.forget, b["domain"], b["decider"], b["alias"])

    async def job(r):
        return await call(light, app.job, r.match_info["id"])

    async def ask(r):
        b = await body(r)
        return await call(db_pool, app.ask, b["domain"], b["decider"], b.get("labels", "data"),
                          b.get("reference", "data"), b["sql"], float(b.get("threshold", 0.5)))

    async def lineage(r):
        b = await body(r)
        return await call(db_pool, app.lineage, b["domain"], b["decider"], b.get("labels", "data"), b["sql"],
                          b["key_col"], b["key"])

    async def calib_sample(r):
        b = await body(r)
        return await call(db_pool, app.calib_sample, b["domain"], b["decider"], b["alias"],
                          b.get("reference", "data"), int(b.get("n", 20)), int(b.get("seed", 1)))

    async def calib_fit(r):
        b = await body(r)
        return await call(db_pool, app.calib_fit, b["domain"], b["decider"], b["alias"], b["items"],
                          b.get("reference", "data"), b.get("labels", "data"), b.get("query", ""))

    async def calib_reset(r):
        b = await body(r)
        return await call(db_pool, app.calib_reset, b["domain"], b["decider"], b["alias"])

    async def leaderboard(r):
        b = await body(r)
        return await call(light, app.leaderboard, b["domain"], b.get("labels", "data"), b.get("reference", "data"))

    async def game_next(r):
        b = await body(r)
        seed = b.get("seed")
        return await call(light, app.game_next, b.get("domain", "vehicles"),
                          int(seed) if seed is not None else int(time.time() * 1000) % 2 ** 31)

    async def game_vote(r):
        b = await body(r)
        return await call(light, app.game_vote, b["domain"], int(b["pos"]), b["atom"], b["vote"],
                          b.get("voter", ""))

    async def game_tally(r):
        return await call(light, app.game_tally, r.query.get("domain"))

    async def plan_start(r):
        b = await body(r)
        return await call(db_pool, app.plan_start, b["domain"], b["decider"], b.get("labels", "data"),
                          b.get("reference", "data"), b["qid"], int(b.get("budget", 40)))

    async def plan_label(r):
        b = await body(r)
        return await call(db_pool, app.plan_label, b["session"], b.get("label"), int(b.get("auto", 0)))

    async def favicon(_):
        return web.FileResponse(STATIC / "favicon.svg")

    async def no_api(r):
        return web.json_response({"error": f"no such API: {r.method} {r.path}"}, status=404)

    @web.middleware
    async def json_errors(request, handler):
        """A malformed request to the API (bad JSON, a missing field) is a 400 with a message, not a 500 page."""
        try:
            return await handler(request)
        except web.HTTPException:
            raise
        except Exception as e:      # noqa: BLE001
            if not request.path.startswith("/api/"):
                raise
            what = f"missing field {e}" if isinstance(e, KeyError) else str(e)
            return web.json_response({"error": f"bad request: {what}"[:800]}, status=400)

    async def no_stale(request, response):
        """The interface's files revalidate on every load, so a page never mixes old and new scripts."""
        if request.path.startswith("/static/") or request.path in ("/", "/vote", "/tally"):
            response.headers["Cache-Control"] = "no-cache"

    async def visitor_static(r):
        name = r.match_info["name"]
        if ".." in name.split("/") or not any(name == a or (a.endswith("/") and name.startswith(a))
                                              for a in VISITOR_STATIC):
            raise web.HTTPNotFound()
        return web.FileResponse(STATIC / name)

    w = web.Application(client_max_size=(64 * 1024 if visitor else 8 * 1024 * 1024), middlewares=[json_errors])
    w.on_response_prepare.append(no_stale)
    if visitor:
        w.add_routes([
            web.get("/", page("vote.html")), web.get("/vote", page("vote.html")), web.get("/tally", page("tally.html")),
            web.post("/api/game/next", game_next), web.post("/api/game/vote", game_vote),
            web.get("/api/game/tally", game_tally),
            web.get("/static/{name:.+}", visitor_static),
            web.get("/favicon.ico", favicon),
            web.route("*", "/api/{tail:.*}", no_api),
        ])
        return w
    w.add_routes([
        web.get("/", page("index.html")), web.get("/vote", page("vote.html")), web.get("/tally", page("tally.html")),
        web.get("/api/meta", meta), web.get("/api/health", health),
        web.post("/api/explain", explain), web.post("/api/run", run), web.get("/api/job/{id}", job),
        web.post("/api/forget", forget),
        web.post("/api/ask", ask), web.post("/api/lineage", lineage),
        web.post("/api/calib/sample", calib_sample), web.post("/api/calib/fit", calib_fit),
        web.post("/api/calib/reset", calib_reset),
        web.post("/api/leaderboard", leaderboard),
        web.post("/api/game/next", game_next), web.post("/api/game/vote", game_vote),
        web.get("/api/game/tally", game_tally),
        web.post("/api/plan/start", plan_start), web.post("/api/plan/label", plan_label),
        web.static("/static", STATIC),
        web.get("/favicon.ico", favicon),
        web.route("*", "/api/{tail:.*}", no_api),
    ])
    return w


def has_display() -> bool:
    """False in an SSH session or on Linux without a desktop, where a browser opens in the terminal or nowhere."""
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        return False
    return not sys.platform.startswith("linux") or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def vote_url(host: str, port: int) -> str | None:
    """The address other devices on the network use to vote, given the visitor listener's host and port."""
    if host in ("127.0.0.1", "localhost", "::1"):
        return None
    if host not in ("0.0.0.0", "::", ""):
        return f"http://{host}:{port}/vote"
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))           # no packet is sent: this only picks the outgoing interface
            return f"http://{s.getsockname()[0]}:{port}/vote"
    except OSError:
        return None


def main(args, configs: list[str], starting: frozenset = frozenset()) -> None:
    """Load the datasets, report the live deciders (`starting`: those launched alongside, still loading) and serve."""
    from .. import __version__
    t0 = time.time()
    print(f"DecideSQL {__version__}: loading the datasets", flush=True)
    app = App(args.domains, configs, log=lambda m: print(m, flush=True))
    for d in app.domains.values():
        d.compiled()
    health = app.health()
    if health:
        for n, h in health.items():
            state = ("online" if h["ok"] else "starting: the header turns green when it is ready" if n in starting
                     else "offline: start it with `decide-sql serve` (or `decide-sql demo --live`)" if h["laptop"]
                     else "offline")
            print(f"  live      {n} at {h['url']}: {state}", flush=True)
    else:
        print("  live      none configured: recorded decisions only", flush=True)
    host = "localhost" if args.host in ("127.0.0.1", "localhost", "0.0.0.0", "::", "") else args.host
    url = f"http://{host}:{args.port}"
    vport = getattr(args, "visitor_port", None)
    vhost = getattr(args, "visitor_host", "0.0.0.0")
    if vport:
        app.vote_url = getattr(args, "vote_url", None) or vote_url(vhost, vport)
    print(f"ready in {time.time() - t0:.0f}s: open {url}   (Ctrl-C to stop)", flush=True)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(f"  warning   the full interface, which runs any SQL, listens on {args.host}: keep it inside a "
              "container or on a trusted network", flush=True)
    if vport:
        print(f"  voting    {app.vote_url or f'port {vport}'} for other devices: the vote and the tally only "
              f"(the tally, with a QR code, is at {url}/tally)", flush=True)
    w = build(app)
    if getattr(args, "open", False):
        if has_display():
            async def open_browser(_):
                import webbrowser
                webbrowser.open(url)
            w.on_startup.append(open_browser)
        else:
            print("  browser   not opened: this machine has no display (open the address above from yours)", flush=True)
    sites = [(w, args.host, args.port)] + ([(build(app, visitor=True), vhost, vport)] if vport else [])
    try:
        asyncio.run(serve(sites))
    except OSError as e:
        raise SystemExit(f"decide-sql demo: cannot listen ({e.strerror}); is another demo running? Stop it, or use "
                         "--port (and --visitor-port)") from None
    except KeyboardInterrupt:
        pass
    finally:
        app.close()
        print("stopped", flush=True)


async def serve(sites: list[tuple[web.Application, str, int]]) -> None:
    """Serve each application on its own address until interrupted (one runner per application)."""
    runners = []
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):     # Windows: Ctrl-C raises KeyboardInterrupt instead
            pass
    try:
        for w, host, port in sites:
            r = web.AppRunner(w)
            await r.setup()
            runners.append(r)
            await web.TCPSite(r, host, port).start()
        await stop.wait()
    finally:
        for r in reversed(runners):
            await r.cleanup()
