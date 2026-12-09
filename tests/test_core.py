# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""Fast tests on the shipped bundle (Vehicles; no model calls, no downloads)."""

from __future__ import annotations

import os
import tempfile

import numpy as np
import pytest

os.environ.setdefault("DECIDE_SQL_HOME", tempfile.mkdtemp(prefix="decide-sql-test-"))

from decide_sql import DecideSQL, as_question  # noqa: E402
from decide_sql.calibration import apply_map, ece, platt, stratified_sample  # noqa: E402
from decide_sql.lineage import pb_tail  # noqa: E402
from decide_sql.serve import hypothesis  # noqa: E402

CRASH_NO_FIRE = """SELECT v.vid, p_any(decide(c.narrative, 'crash')) * p_none(decide(c.narrative, 'fire')) AS p
FROM vehicle v JOIN tier_s USING (vid) JOIN complaint c USING (vid) GROUP BY ALL ORDER BY p DESC"""


def test_platt_recovers_a_known_map():
    rng = np.random.default_rng(0)
    p = rng.uniform(0.01, 0.99, 20000)
    true = apply_map((0.6, -0.8), p)
    y = (rng.uniform(size=len(p)) < true).astype(int)
    a, b = platt(p, y)
    assert abs(a - 0.6) < 0.05 and abs(b + 0.8) < 0.08
    assert ece(apply_map((a, b), p), y) < ece(p, y)


def test_stratified_sample_weights_sum_to_population():
    p = np.random.default_rng(1).uniform(size=1000)
    idx, w = stratified_sample(p, 200, np.random.default_rng(2))
    assert len(idx) == 200 and abs(w.sum() - 1000) < 1e-6


def test_pb_tail():
    assert pb_tail([0.5, 0.5], 1) == pytest.approx(0.75)
    assert pb_tail([1, 1, 0], 2) == pytest.approx(1.0)
    assert pb_tail([0.2] * 3, 0) == 1.0


def test_question_and_hypothesis():
    q = as_question("the driver lost power steering")
    assert q == "Answer yes if, according to this text, the driver lost power steering, and no otherwise."
    assert hypothesis(q) == "According to this text, the driver lost power steering."
    assert hypothesis("Answer yes if the critic's review of the movie is positive (fresh), and no otherwise.") == \
        "The critic's review of the movie is positive (fresh)."


def test_recorded_query_and_explain():
    with DecideSQL("vehicles", decider="pplx-decider", live=False) as db:
        df = db.df(CRASH_NO_FIRE)
        assert len(df) == 300 and int((df.p > 0.5).sum()) == 64 and db.calls == 0 and db.missing == 0
        info = db.explain(CRASH_NO_FIRE)
    assert info["decisions"] == 11864 and info["recorded"] == 11864 and info["texts"] == 5932


def test_unrecorded_predicate_is_null_without_a_live_decider():
    with DecideSQL("vehicles", decider="pplx-decider", live=False) as db:
        df = db.df("SELECT decide(narrative, 'the driver lost power steering') AS p FROM complaint LIMIT 5")
        assert df.p.isna().all() and db.missing == 5


def test_demo_app_scenarios():
    from decide_sql.demo.app import App
    from decide_sql.demo.domains import CONFIG
    app = App(["vehicles"], [])
    sql = CONFIG["vehicles"]["examples"][0]["sql"]
    r = app.ask("vehicles", "pplx-decider", "data", "data", sql)
    assert r["summary"]["answers"] == 64 and r["summary"]["errors"] == 16
    assert app.ask("vehicles", "pplx-decider", "data", "text", sql)["summary"]["errors"] == 9
    row = next(x for x in r["rows"] if "TERRAIN 2023" in x["cells"][1])
    lin = app.lineage("vehicles", "pplx-decider", "data", sql, "vid", row["key"])
    wood = next(d for d in lin["decisions"] if "piece of wood" in d["text"] and d["atom"] == "crash")
    assert wood["refs"]["data"] == 0 and wood["refs"]["text"]["final"] == "yes"
    lb = app.leaderboard("vehicles", "text", "text")
    assert lb["ranks"]["text|text"]["pplx-decider"] == 1
    q = next(x["qid"] for x in app.plan_queries(app.domains["vehicles"]) if "towed" in x["description"])
    p = app.plan_start("vehicles", "pplx-decider", "data", "data", q, 40)
    assert p["curves"]["planner"][-1]["actual"] <= p["curves"]["planner"][0]["actual"] / 2 + 1
    app.close()


def test_config_names_resolve_to_own_then_shipped(monkeypatch, tmp_path):
    from decide_sql.deciders import Registry, resolve_config

    monkeypatch.setenv("DECIDE_SQL_HOME", str(tmp_path))
    assert resolve_config("local").parent.name == "configs"            # shipped
    own = tmp_path / "configs" / "my-gpu.toml"
    own.parent.mkdir()
    own.write_text('[deciders.pplx-flash]\nurl = "http://gpu:8401"\nmodel = "pplx-decider-flash-v1.2"\n')
    assert resolve_config("my-gpu") == own                               # one of your own, by name
    assert Registry.load(["my-gpu"]).get("pplx-flash") is not None
    with pytest.raises(FileNotFoundError):
        resolve_config("no-such-config")


def test_your_own_database_with_a_config(tmp_path):
    import duckdb

    path = tmp_path / "tickets.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE ticket AS SELECT 1 AS id, 'The app crashes on start.' AS body")
    con.close()
    with DecideSQL(str(path), decider="nli-deberta", config="local") as db:
        assert db.domain is None and db.registry.get("nli-deberta") is not None
    with DecideSQL(str(path), decider="nli-deberta", config="none") as db:
        df = db.df("SELECT decide(body, 'the customer reports a bug') AS p FROM ticket")
        assert df.p.isna().all() and db.missing == 1 and db.calls == 0


# ------------------------------------------------------------------------------------------ semantics on synthetic data
def synthetic(tmp_path, decider: str, rows: list[tuple], scores: dict[str, dict[str, float]]):
    """A database with table t(id, g, body) and recorded scores {predicate: {text: p}} for a decider of its own."""
    import duckdb

    from decide_sql.engine import store_for
    from decide_sql.util import h

    path = tmp_path / f"{decider}.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE t (id INTEGER, g INTEGER, body VARCHAR)")
    con.executemany("INSERT INTO t VALUES (?, ?, ?)", rows)
    con.execute("CREATE TABLE part (id INTEGER, part VARCHAR)")
    con.execute("INSERT INTO part VALUES (1, 'a'), (1, 'b'), (2, 'a')")
    con.close()
    st = store_for(decider, None)
    for pred, ps in scores.items():
        st.put(as_question(pred), [h(x) for x in ps], list(ps.values()))
    return str(path)


def test_explain_reaches_decisions_behind_a_calibrated_filter(tmp_path):
    rows = [(i, 1, f"text {i}") for i in range(4)]
    path = synthetic(tmp_path, "syn-explain", rows, {"a": {f"text {i}": 0.99 for i in range(4)},
                                                    "b": {f"text {i}": 0.3 for i in range(4)}})
    q = """WITH f AS MATERIALIZED (SELECT id, body, decide(body, 'a') AS pa FROM t)
           SELECT id, decide(body, 'b') AS pb FROM f WHERE pa >= 0.5"""
    with DecideSQL(path, decider="syn-explain", config="none") as db:
        db.maps[db.question("a")] = (1.0, -2.0)            # turns the placeholder 0.5 into 0.12 if applied
        size = __import__("decide_sql.engine", fromlist=["x"]).store_for("syn-explain", None).size()
        info = db.explain(q)
        by_q = {x["question"]: x["decisions"] for x in info["questions"]}
        assert by_q == {db.question("a"): 4, db.question("b"): 4}
        assert len(db.df(q)) == 4                              # calibrated 0.99 stays above 0.5: the run asks b too
        strict = db.explain(q.replace(">= 0.5", "> 0.5"))     # the documented limit: > 0.5 drops every row
        assert {x["question"]: x["decisions"] for x in strict["questions"]} == {db.question("a"): 4}
        assert db.calls == 0
    assert __import__("decide_sql.engine", fromlist=["x"]).store_for("syn-explain", None).size() == size


def test_aggregates_are_null_for_a_group_with_a_missing_decision(tmp_path):
    rows = [(1, 1, "x1"), (2, 1, "x2"), (3, 2, "x3"), (4, 2, "gone"), (5, 3, "gone"), (6, 3, "gone too")]
    path = synthetic(tmp_path, "syn-null", rows, {"a": {"x1": 0.5, "x2": 0.5, "x3": 0.5}})
    agg = ("SELECT g, p_any(decide(body, 'a')) AS pa, p_none(decide(body, 'a')) AS pn, "
           "p_count(decide(body, 'a')) AS pc, p_var(decide(body, 'a')) AS pv, sum(decide(body, 'a')) AS s "
           "FROM t GROUP BY g ORDER BY g")
    with DecideSQL(path, decider="syn-null", config="none") as db:
        df = db.df(agg)
        assert df.pa.tolist()[0] == pytest.approx(0.75) and df.pn[0] == pytest.approx(0.25)
        assert df.pc[0] == pytest.approx(1.0) and df.pv[0] == pytest.approx(0.5)
        assert df[["pa", "pn", "pc", "pv"]].iloc[1:].isna().all().all()     # mixed and entirely unknown groups
        assert df.s[1] == pytest.approx(0.5)                                # DuckDB's sum skips the NULL
        assert db.missing == 2                                              # distinct texts: 'gone', 'gone too'
        empty = db.df(agg.replace("FROM t GROUP BY g ORDER BY g", "FROM t WHERE id < 0").replace("g, ", "", 1))
        assert empty.iloc[0][["pa", "pn", "pc", "pv"]].tolist() == [0, 1, 0, 0]


def test_one_row_per_event_and_equal_probabilities_stay_distinct_events(tmp_path):
    rows = [(1, 1, "same text"), (2, 1, "same text")]        # two items with one text: one decision, two events
    path = synthetic(tmp_path, "syn-events", rows, {"a": {"same text": 0.5}})
    with DecideSQL(path, decider="syn-events", config="none") as db:
        assert db.explain("SELECT p_any(decide(body, 'a')) FROM t")["decisions"] == 1
        assert db.df("SELECT p_any(decide(body, 'a')) AS p FROM t").p[0] == pytest.approx(0.75)
        # item 1 has two parts: the join repeats its event, and p_any counts it twice
        joined = "SELECT p_any(decide(t.body, 'a')) AS p FROM t JOIN part USING (id)"
        assert db.df(joined).p[0] == pytest.approx(0.875)
        once = "SELECT p_any(decide(body, 'a')) AS p FROM (SELECT DISTINCT t.id, t.body FROM t JOIN part USING (id))"
        assert db.df(once).p[0] == pytest.approx(0.75)


def test_without_external_access_sql_cannot_touch_files(tmp_path):
    import duckdb

    secret = tmp_path / "secret.csv"
    secret.write_text("a\n1\n")
    path = synthetic(tmp_path, "syn-lock", [(1, 1, "x")], {"a": {"x": 0.9}})
    with DecideSQL(path, decider="syn-lock", config="none", external_access=False) as db:
        assert db.df("SELECT decide(body, 'a') AS p FROM t").p[0] == pytest.approx(0.9)
        for q in [f"SELECT * FROM read_csv('{secret}')", f"COPY (SELECT 1) TO '{tmp_path / 'out.csv'}'",
                  f"ATTACH '{tmp_path / 'other.duckdb'}' AS o", "SET enable_external_access = true"]:
            with pytest.raises((duckdb.PermissionException, duckdb.InvalidInputException)):
                db.df(q)
    assert not (tmp_path / "out.csv").exists() and not (tmp_path / "other.duckdb").exists()
    with DecideSQL(path, decider="syn-lock", config="none") as db:          # the Python API keeps file access
        assert len(db.df(f"SELECT * FROM read_csv('{secret}')")) == 1


def test_missing_llm_decisions_leave_answers_unknown():
    """Regression checkpoints for this bundle: GPT-4.1's missing decisions on Vehicles tier S."""
    q = ("SELECT count(*) FILTER (WHERE p IS NULL) AS unknown FROM (SELECT vid, p_any(decide(narrative, '{}')) AS p "
         "FROM complaint JOIN tier_s USING (vid) GROUP BY vid)")
    with DecideSQL("vehicles", decider="gpt-4.1", live=False) as db:
        got = {a: int(db.df(q.format(a)).unknown[0]) for a in ["fire", "crash", "injury", "towed", "police"]}
    assert got == {"fire": 22, "crash": 14, "injury": 21, "towed": 19, "police": 300}   # police: never recorded
    with DecideSQL("vehicles", decider="pplx-decider", live=False) as db:
        assert int(db.df(q.format("towed")).unknown[0]) == 0
