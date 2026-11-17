# SQL and Python API

DecideSQL is a Python package. `DecideSQL` opens a DuckDB connection, registers the `decide` functions on it, and runs
SQL. Everything else in DuckDB's SQL dialect works as usual.

```python
from decide_sql import DecideSQL

with DecideSQL("vehicles", decider="pplx-decider") as db:
    df = db.df("SELECT cid, decide(narrative, 'towed') AS p FROM complaint ORDER BY p DESC LIMIT 10")
```

## Opening a database

```python
DecideSQL(database="vehicles", decider="pplx-decider", *, config=None, registry=None, live=True, maps=None, threads=2)
```

| Argument | Meaning |
|---|---|
| `database` | A bundled dataset (`"vehicles"`, `"movies"`, `"products"`) or the path of a DuckDB database. A path is attached read-only, and its tables are queried by name. Vehicles is built in `$DECIDE_SQL_HOME` on first use; Movies and Products must be fetched first ([datasets.md](datasets.md)). |
| `decider` | The decider that answers `decide()`: a recorded one, one with a live endpoint, or a cascade (see [Deciders](#deciders)). |
| `config` | The live deciders: configuration names or TOML paths, as a list or separated by commas (`"local,gpu-server"`). `"none"` turns live deciders off. The default is `$DECIDE_SQL_CONFIG`. See [deciders.md](deciders.md). |
| `registry` | Live deciders already loaded with `decide_sql.deciders.Registry.load()`, instead of `config`. |
| `live` | `False` answers from the decision store only, even when a live endpoint is configured. |
| `maps` | Calibration maps, `{question: (a, b)}`. See [Calibration](#calibration). |
| `threads` | DuckDB's thread count. |

| Method | Does |
|---|---|
| `db.df(sql)` | runs a query and returns a pandas DataFrame |
| `db.sql(sql, params=None)` | returns a DuckDB relation; with `params`, executes the query and returns the connection |
| `db.explain(sql)` | returns the decisions a query needs, without calling a model |
| `db.prefetch(sql)` | decides a query's missing decisions on the live decider, without running the query; returns counts |
| `db.prob(texts, predicate, calibrated=True)` | returns the probabilities for a list of texts, as a NumPy array |
| `db.question(predicate)` | returns the question that a predicate is sent as |
| `db.set_decider(name)` | switches the decider |
| `db.close()` | closes the connection; leaving a `with` block does the same |

`db.calls` counts the live decisions made so far, and `db.missing` the NULL decisions of the last `db.df()` query
(distinct pairs of text and predicate).

## SQL functions

| Function | Returns |
|---|---|
| `decide(text, predicate)` | P(yes), calibrated when `db.maps` has a map for the question |
| `decide_raw(text, predicate)` | P(yes) as the decider returns it |

Four aggregates combine the decisions of a group:

| Aggregate | Definition | Meaning |
|---|---|---|
| `p_any(p)` | 1 − ∏(1 − p) | the probability that at least one decision in the group is yes |
| `p_none(p)` | ∏(1 − p) | the probability that none is |
| `p_count(p)` | Σ p | the expected number of yes decisions |
| `p_var(p)` | Σ p(1 − p) | the variance of that number |

Each aggregate is NULL for a group in which a decision is NULL (see [Missing decisions](#missing-decisions)), and an
empty group is a no: `p_any` is 0, `p_none` 1, `p_count` and `p_var` 0. DuckDB's own `sum(p)` gives the same expected
count but skips NULLs.

The aggregates treat each row of the group as an independent event: the item the row is about (a complaint, a review)
with the predicate. Two rows with identical texts get the same probability, because the store keeps one decision per
text and predicate, but they are still two events. Two consequences:

- **One row per event.** A join that repeats an item within a group, such as complaints joined with their several
  components and grouped by vehicle, counts that complaint's event once per repetition. Remove the repetition before
  aggregating, for example with a subquery that selects each complaint once, keyed by its identifier (never with
  `DISTINCT` on the probability, which also merges different complaints that happen to have the same one).
- **Independence is an assumption.** Decisions about one vehicle or one movie are often correlated, so answer
  probabilities computed under independence tend to be overconfident.

They compose with ordinary SQL. Multiplying the decisions of one text asks for both predicates in the same text;
multiplying the results of two aggregates asks for both in the group:

```sql
-- vehicles with a complaint that reports both a brake problem and a police report
SELECT vid, p_any(decide(narrative, 'brakes') * decide(narrative, 'police')) AS p
FROM complaint GROUP BY vid ORDER BY p DESC;

-- vehicles with a towing complaint and an injury complaint (possibly the same one)
SELECT vid, p_any(decide(narrative, 'towed')) * p_any(decide(narrative, 'injury')) AS p
FROM complaint GROUP BY vid ORDER BY p DESC;

-- the expected number of fire complaints per make, with a normal-approximation interval
SELECT v.make,
       p_count(decide(c.narrative, 'fire')) AS expected,
       p_count(decide(c.narrative, 'fire')) - 1.96 * sqrt(p_var(decide(c.narrative, 'fire'))) AS low,
       p_count(decide(c.narrative, 'fire')) + 1.96 * sqrt(p_var(decide(c.narrative, 'fire'))) AS high
FROM complaint c JOIN vehicle v USING (vid)
GROUP BY v.make ORDER BY expected DESC;
```

A probability can also be compared with a threshold like any other value (`WHERE decide(narrative, 'fire') > 0.5`),
but the answer then loses its probability.

### Predicates

A predicate is either the name of one of a bundled dataset's predicates or any phrase:

| Dataset | Named predicates |
|---|---|
| Vehicles | `fire`, `crash`, `injury`, `towed`, `police`, `medical`, `brakes`, `airbags`, `steering` |
| Movies | `positive` |
| Products | `positive`, `negative` |

A name stands for the question that DecideBench asks, listed in [`data/questions.json`](../data/questions.json). A
phrase is turned into a question in the same style:

```python
>>> db.question("the driver lost power steering")
'Answer yes if, according to this text, the driver lost power steering, and no otherwise.'
```

A string that already starts with "Answer yes" or ends with a question mark is sent unchanged.

### Missing decisions

A decision is NULL, never a no, when the store does not have it and no live decider can answer it, and also when the
model refused or its answer could not be parsed. An aggregate over a group with a NULL decision is NULL as well, so an
answer that rests on a missing decision is unknown rather than a no. The recorded decisions of some LLMs have such
gaps (GPT-4.1 has no decision for 91 of its 23,872 on Vehicles), while the decision models have none.

Rows with no item at all, such as the NULL texts of an outer join, are NULL decisions too and make the group NULL.
Use an inner join, or filter those rows, when a group may have no items.

## Deciders

A decider is chosen with the `decider` argument or with `db.set_decider()`. There are three kinds.

**Recorded deciders.** The repository includes the decisions of 18 deciders on DecideBench's texts (17 on Products).
The three decision models cover every named predicate. The other deciders cover `fire`, `crash`, `injury` and `towed`
on Vehicles, and every predicate on Movies and Products.

| Family | Deciders |
|---|---|
| Decision models | `pplx-decider`, `pplx-flash`, `elephant-1` |
| Open LLMs | `gpt-oss-120b`, `gpt-oss-120b-8shot`, `llama-4-maverick`, `llama-4-maverick-8shot`, `mistral-large-3`, `mistral-large-3-8shot`, `mistral-large-3-token` (not on Products), `llama-3.1-405b-token` |
| Hosted LLMs | `gpt-4.1`, `gpt-4.1-token`, `gemini-2.5-flash`, `gemini-2.5-flash-token` |
| Small models | `nli-deberta`, `nli-bart`, `gliclass` |

The `-8shot` deciders were prompted with eight labeled examples. The `-token` deciders take P(yes) from the model's
token probabilities instead of its stated confidence. [`data/deciders.json`](../data/deciders.json) has each decider's
model and, where they were measured, its tokens, latency or price per decision.

**Live deciders.** A decider with an endpoint in the configuration answers the decisions that the store does not have.
A decider can be both recorded and live: the store answers the named predicates, and the endpoint answers new ones.
[deciders.md](deciders.md) explains how to serve and configure them.

**Cascades.** `cascade:FIRST>SECOND@LO-HI` keeps the first decider's calibrated probability when it is outside the
band [LO, HI], and takes the second decider's decision when it is inside:

```python
db = DecideSQL("vehicles", decider="cascade:pplx-decider>gpt-4.1@0.2-0.8")
```

## Calibration

`db.maps` is empty by default, so `decide()` returns the decider's own probability until a map is registered for the
question. A Platt map, q = σ(a · logit(p) + b), is fitted on labeled texts with `platt`. Drawing the texts in strata
of the probability with `stratified_sample` makes it likely that rare positives are among them:

```python
import numpy as np
from decide_sql import DecideSQL, bundle
from decide_sql.calibration import platt, stratified_sample

db = DecideSQL("vehicles", decider="pplx-decider")
texts = bundle.items("vehicles").text.tolist()
labels = bundle.reference_values("vehicles", "data", "fire")   # the complaint form's fire field

p = db.prob(texts, "fire", calibrated=False)
idx, w = stratified_sample(p, 200, np.random.default_rng(0))
db.maps[db.question("fire")] = platt(p[idx], labels[idx], w)
```

Maps are keyed by question only, so set them again after switching to another decider. On your own data, label a few
hundred texts and fit the map the same way, with `db.prob(your_texts, predicate, calibrated=False)`.
`decide_sql.calibration` also has `ece`, the expected calibration error, and `reliability`, the points of a reliability
diagram. The web interface fits a map from 200 labels for every decider and predicate.

## Explain and prefetch

`db.explain(sql)` runs the query with every decision set to a placeholder of 0.5 and records the decisions it reaches.
It calls no model.

```python
>>> info = db.explain("""
...     SELECT v.vid, p_any(decide(c.narrative, 'crash')) * p_none(decide(c.narrative, 'fire')) AS p
...     FROM vehicle v JOIN complaint c USING (vid)
...     GROUP BY ALL""")
>>> {k: info[k] for k in ("decisions", "recorded", "missing", "texts")}
{'decisions': 11864, 'recorded': 11864, 'missing': 0, 'texts': 5932}
```

`info["questions"]` breaks the counts down by question. A decision is a distinct pair of text and predicate of the
query's decider: rows with identical texts need one decision, and `prefetch()` may pack several decisions about one
text into one request. `recorded` counts the decisions already in the store and `missing` the others; the web
interface also prices all the decisions as if none were stored ("from scratch").

`explain()` runs the query; it does not analyze the SQL. Its counts are exact when which decisions the query reaches
does not depend on decisions, as in queries that carry probabilities to the answer. A filter, `CASE`, join or `LIMIT`
on a `decide()` value sees the uncalibrated placeholder 0.5 for every row instead: after `>= 0.5` every later decision
is counted, after `> 0.5` none is, and in general the count is neither an upper nor a lower bound. For a cascade,
`explain()` counts the first decider's decisions; how many reach the second depends on the probabilities.

`db.prefetch(sql)` decides a query's missing decisions on the live decider, so that a later `db.df(sql)` needs no
model call. It packs every question about one text into one request, accepts a `progress(done, total)` callback, and
returns the counts of `explain()` with the number of decisions fetched.

## The decision store

Every live decision is written to `$DECIDE_SQL_HOME/store/<decider>/` as Parquet files with the columns `qh`,
`question`, `ih` and `p`. `qh` and `ih` are prefixes of the SHA-1 hashes of the question and of the text, so a
decision is found again whatever table or query the text comes from, and is not requested again. Recorded decisions are
read from the repository into memory and are not written there.

A decision is identified by the decider's name, the question and the text, not by the model's revision, the prompt,
packing or the endpoint. If you change any of these for a decider, give it a new name in the configuration (a new name
starts with an empty store), or use another `DECIDE_SQL_HOME`; otherwise the old decisions are reused.

Several processes can write to one store: each writes its own files, under unique names, and a file appears only once
complete. A process does not see the decisions that another one writes after it started, so two processes may ask a
live decider for the same decision. Do not run `forget()` or delete files while another process writes to the same
decider's folder.

To decide a predicate again, delete its decisions:

```python
from decide_sql.engine import store_for

store_for("nli-deberta", None).forget(db.question("the customer reports a bug"))
```

Deleting the decider's folder also clears its live decisions, once the process is restarted.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `DECIDE_SQL_HOME` | `~/.cache/decide-sql` | built datasets, downloads, the decision store, votes, and your own decider configurations (`configs/`) |
| `DECIDE_SQL_CONFIG` | unset | the live deciders when none are given; when unset, Python uses none and the `decide-sql` commands use `local` |
| `DECIDE_SQL_BUNDLE` | the checkout's `data/` | where the bundled data is, when the package is installed outside a checkout |
