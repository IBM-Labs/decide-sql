# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""The demo server's API, the decision store and the command line (Vehicles; no model calls, no downloads)."""

from __future__ import annotations

import asyncio
import os
import tempfile

import pytest

os.environ.setdefault("DECIDE_SQL_HOME", tempfile.mkdtemp(prefix="decide-sql-test-"))

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from decide_sql.cli import main as cli  # noqa: E402
from decide_sql.demo.app import App  # noqa: E402
from decide_sql.demo.domains import CONFIG  # noqa: E402
from decide_sql.demo.server import build  # noqa: E402
from decide_sql.store import Store  # noqa: E402

SQL = CONFIG["vehicles"]["examples"][0]["sql"]
OWN = "SELECT decide(narrative, 'a child was in the car') AS p FROM complaint LIMIT 3"


@pytest.fixture(scope="module")
def app():
    a = App(["vehicles"], [], log=lambda m: None)
    yield a
    a.close()


def call(app, method: str, path: str, body=None):
    """(status, JSON or text, headers) of one request to the demo server."""
    async def go():
        async with TestClient(TestServer(build(app))) as c:
            r = await c.request(method, path, json=body)
            data = await (r.json() if r.content_type == "application/json" else r.text())
            return r.status, data, r.headers
    return asyncio.run(go())


def test_store_flush_after_forget_keeps_every_shard(tmp_path):
    st = Store("t", root=tmp_path)
    for q in ["a", "b", "c"]:                      # three shards
        st.put(q, ["x"], [0.5])
        st.flush()
    st.forget("b")                                 # removes the second shard
    st.put("d", ["x"], [0.9])
    st.flush()                                     # must not overwrite the third
    again = Store("t", root=tmp_path)
    assert {again.questions[k] for k in again.questions} == {"a", "c", "d"}


def test_store_creates_no_folder_until_it_has_decisions(tmp_path):
    Store("ref:nothing", root=tmp_path)
    assert not any(tmp_path.iterdir())


def test_meta_lists_the_scenarios_inputs(app):
    status, m, _ = call(app, "GET", "/api/meta")
    assert status == 200 and m["version"] and "vehicles" in m["domains"]
    v = m["domains"]["vehicles"]
    assert v["examples"] and v["plan_queries"] and any(d["name"] == "pplx-decider" for d in v["deciders"])
    assert m["live"] == {} and {u["key"] for u in m["unavailable"]} == {"movies", "products"}


def test_explain_and_ask_through_the_api(app):
    status, ex, _ = call(app, "POST", "/api/explain", {"domain": "vehicles", "decider": "pplx-decider", "sql": SQL})
    assert status == 200 and ex["decisions"] == 11864 and ex["missing"] == 0
    status, r, _ = call(app, "POST", "/api/ask", {"domain": "vehicles", "decider": "pplx-decider", "labels": "data",
                                                   "reference": "text", "sql": SQL})
    assert status == 200 and r["summary"]["answers"] == 64 and r["summary"]["errors"] == 9


def test_errors_are_json_with_a_message(app):
    status, r, _ = call(app, "POST", "/api/ask", {"domain": "vehicles", "decider": "pplx-decider",
                                                   "sql": "SELECT nope FROM complaint"})
    assert status == 400 and "nope" in r["error"]
    status, r, _ = call(app, "POST", "/api/ask", {"decider": "pplx-decider"})
    assert status == 400 and "missing field" in r["error"]
    status, r, _ = call(app, "GET", "/api/nothing")
    assert status == 404 and "no such API" in r["error"]


def test_a_new_predicate_without_a_live_decider_fails_fast_and_says_why(app):
    status, r, _ = call(app, "POST", "/api/run", {"domain": "vehicles", "decider": "pplx-decider", "sql": OWN})
    assert status == 400 and "no live endpoint" in r["error"]


def test_the_interface_is_served_and_revalidated(app):
    for path in ["/", "/vote", "/tally", "/static/app.js", "/static/vendor/carbon.css"]:
        status, _, headers = call(app, "GET", path)
        assert status == 200 and headers["Cache-Control"] == "no-cache", path


def test_the_tours_votes_leave_the_tally_alone(app, tmp_path):
    app.votes_path = tmp_path / "votes.jsonl"
    g = app.game_next("vehicles", seed=3)
    app.game_vote("vehicles", g["pos"], g["atom"], "yes", "tour")
    assert app.game_tally()["votes"] == 0
    app.game_vote("vehicles", g["pos"], g["atom"], "yes", "web")
    assert app.game_tally()["votes"] == 1
    with pytest.raises(ValueError):
        app.game_vote("vehicles", g["pos"], g["atom"], "maybe")


def test_cli_version_and_data_status(capsys):
    with pytest.raises(SystemExit) as e:
        cli(["--version"])
    assert e.value.code == 0 and "decide-sql" in capsys.readouterr().out
    cli(["data", "status"])
    out = capsys.readouterr().out
    assert "vehicles" in out and "decide-sql data fetch movies" in out


def test_independent_writers_keep_every_decision(tmp_path):
    import subprocess
    import sys
    code = ("import sys, pathlib; from decide_sql.store import Store; s = Store('w', root=pathlib.Path(sys.argv[1]));"
            "s.put('q', [f'{sys.argv[2]}-{i}' for i in range(50)], [0.5] * 50); s.flush()")
    procs = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path), str(k)]) for k in range(4)]
    assert all(p.wait() == 0 for p in procs)
    st = Store("w", root=tmp_path)
    assert st.size() == 200 and not list((tmp_path / "w").glob(".tmp-*"))


def test_writers_in_the_same_instant_pick_different_shards(tmp_path, monkeypatch):
    import decide_sql.store as store
    monkeypatch.setattr(store.time, "time_ns", lambda: 1)            # two flushes that would share a name by time
    a, b = Store("w", root=tmp_path), Store("w", root=tmp_path)
    a.put("q", ["x"], [0.1])
    b.put("q", ["y"], [0.2])
    a.flush()
    b.flush()
    assert Store("w", root=tmp_path).size() == 2


def test_recall_estimate_is_a_ratio_of_expected_counts():
    import numpy as np

    from decide_sql.demo.app import set_stats
    s = set_stats(np.array([1.0, 0.5]), None, 0.75)                 # the set holds the first answer
    assert s["recall_estimate"] == pytest.approx(2 / 3) and s["expected_precision"] == pytest.approx(1.0)
    assert "expected_recall" not in s                               # E[recall] here is 3/4, which this is not
    empty = set_stats(np.array([0.0, 0.0]), None, 0.5)
    assert empty["recall_estimate"] is None and empty["expected_precision"] is None


def test_unknown_answers_and_reference_labels_are_not_negatives():
    import numpy as np

    from decide_sql.demo.app import set_stats
    s = set_stats(np.array([0.9, np.nan, 0.9, 0.2]), np.array([1.0, 1.0, np.nan, 0.0]), 0.5)
    assert s["unknown"] == 1 and s["answers"] == 2                 # the NaN answer is neither in nor out
    assert s["evaluated"] == 2 and s["ref_unknown"] == 1            # the third answer has no reference
    assert s["errors"] == 0 and s["precision"] == 1.0 and s["recall"] == 1.0


def test_ask_shows_answers_that_rest_on_missing_decisions_as_unknown(app):
    r = app.ask("vehicles", "gpt-4.1", "none", "data", SQL)         # GPT-4.1 lacks some crash and fire decisions
    unknown = [x for x in r["rows"] if x["p"] is None]
    assert r["summary"]["unknown"] == len(unknown) > 0 and all(x["in"] is None for x in unknown)
    assert r["summary"]["evaluated"] == len(r["rows"]) - len(unknown)
    assert r["summary"]["missing"] > 0


def test_lineage_is_shown_only_for_queries_shaped_like_an_example(app):
    import re
    other = re.sub(r"'crash'", "'towed'", SQL)                      # another predicate: same lineage
    r = app.ask("vehicles", "pplx-decider", "data", "data", other)
    key = r["rows"][0]["key"]
    assert app.lineage("vehicles", "pplx-decider", "data", other, "vid", key)["decisions"]
    filtered = SQL.replace("GROUP BY ALL", "WHERE c.cid % 2 = 0\nGROUP BY ALL")
    out = app.lineage("vehicles", "pplx-decider", "data", filtered, "vid", key)
    assert out["decisions"] == [] and "not shown" in out["error"]


def test_planner_labels_apply_to_every_answer_of_an_item(app):
    import numpy as np
    d = app.domains["vehicles"]
    qid = next(c.inst.qid for c in d.compiled() if c.inst.template == "T5" and 20 <= c.G <= 1500)
    sid = app.plan_start("vehicles", "pplx-decider", "data", "data", qid, 5)["session"]
    p = app.plans[sid]
    pairs, counts = np.unique(np.stack([p.c.item, p.c.lit]), axis=1, return_counts=True)
    i, lit = pairs[:, np.argmax(counts)]                            # an item in several answers' lineage
    a = p.c.inst.lits[lit].atom
    p.label(int(i), a, 1)
    occ = (p.c.item == i) & (p.c.atom == a)
    assert occ.sum() > 1
    assert np.allclose(p.c.values(p.state())[occ], np.where(p.c.neg[occ], 0.0, 1.0))


def test_planner_with_a_reference_that_lacks_labels(app):
    d = app.domains["vehicles"]
    ref = "llm-ref:gpt-4.1"
    assert ref in d.refs
    for q in app.plan_queries(d):
        v = app.plan_start("vehicles", "pplx-decider", "data", ref, q["qid"], 20)
        if v["evaluated"] < v["answers_total"]:
            break
    else:
        pytest.skip("no planner query rests on a missing GPT-4.1 label")
    p = app.plans[v["session"]]
    assert all(u["truth"] is None or isinstance(u["truth"], bool) for u in v["uncertain"])
    assert all(pt["evaluated"] == v["evaluated"] for pt in v["curves"]["planner"])
    assert all(y is None or y in (0, 1) for y in p.labeled.values())


def test_the_visitor_listener_serves_voting_and_nothing_else(app):
    from decide_sql.demo.server import build as build_app

    async def go():
        async with TestClient(TestServer(build_app(app, visitor=True))) as c:
            out = {}
            for method, path in [("GET", "/vote"), ("GET", "/tally"), ("GET", "/"), ("GET", "/static/app.css"),
                                 ("GET", "/static/vendor/qrcode.mjs"), ("GET", "/api/game/tally"),
                                 ("GET", "/static/app.js"), ("GET", "/static/index.html"),
                                 ("GET", "/static/../server.py"), ("GET", "/api/meta"),
                                 ("POST", "/api/ask"), ("POST", "/api/explain"), ("POST", "/api/run"),
                                 ("POST", "/api/forget"), ("POST", "/api/calib/fit")]:
                r = await c.request(method, path, json={})
                out[(method, path)] = r.status
            r = await c.request("POST", "/api/game/next", json={"domain": "vehicles", "seed": 1})
            out["next"] = r.status
            return out
    st = asyncio.run(go())
    assert all(st[("GET", x)] == 200 for x in ["/vote", "/tally", "/", "/static/app.css", "/static/vendor/qrcode.mjs",
                                                  "/api/game/tally"])
    assert st["next"] == 200
    assert all(st[k] == 404 for k in st if k not in ("next",) and k[1] in (
        "/static/app.js", "/static/index.html", "/static/../server.py", "/api/meta", "/api/ask", "/api/explain",
        "/api/run", "/api/forget", "/api/calib/fit"))
    assert call(app, "POST", "/api/ask", {"domain": "vehicles", "decider": "pplx-decider", "sql": SQL})[0] == 200
