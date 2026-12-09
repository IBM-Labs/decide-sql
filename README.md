# DecideSQL

[![CI](https://github.com/decidesql/decide-sql/actions/workflows/ci.yml/badge.svg)](https://github.com/decidesql/decide-sql/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue.svg)](pyproject.toml)

Semantic SQL that knows how sure it is.

DecideSQL is a semantic query engine built on [DuckDB](https://duckdb.org). It adds a SQL function,
`decide(text, predicate)`, that returns the probability that a natural-language predicate holds for a text. The
probability comes from a *decision model*, an open-weight model trained to answer yes/no questions about a text, rather
than from a prompted LLM. Because every decision is a probability, a query can combine decisions into the probability
of each answer, an expected count, or the expected precision of a result.

![The DecideSQL web interface: a query, the decisions it needs, its answers with their probabilities, and the decisions behind one answer](docs/images/ask.png)

```sql
-- vehicles with a crash complaint but no fire complaint, most likely answers first
SELECT v.make, v.model,
       p_any(decide(c.narrative, 'crash')) * p_none(decide(c.narrative, 'fire')) AS p
FROM vehicle v JOIN complaint c USING (vid)
GROUP BY ALL
ORDER BY p DESC;
```

## Features

- `decide()` and `decide_raw()` run as vectorized DuckDB functions. The `p_any`, `p_none`, `p_count` and `p_var`
  aggregates combine decisions, as independent events, into the probability of a group-level answer and the
  expectation and variance of a count.
- Probabilities can be calibrated with a Platt map fitted on a few hundred labels.
- Every decision is stored, keyed by the decider, the text and the question, so a stored decision is not requested
  again. `explain()` reports how many decisions a query needs, and how many are already stored, before the query runs.
- Deciders are pluggable: decision models on a GPU server, LLMs behind an OpenAI-compatible endpoint, or a zero-shot
  NLI model that runs on a laptop.
- The repository includes recorded decisions for DecideBench, a benchmark of semantic queries over three text
  datasets, from 18 deciders. Queries over these datasets run offline, and deciders can be compared on the same
  queries.
- A web interface runs queries, shows why a row is an answer, calibrates a predicate from your labels, and plans which
  decisions to label.

## Installation

DecideSQL needs Python 3.10 or later and is installed from source:

```bash
git clone https://github.com/decidesql/decide-sql.git
cd decide-sql
pip install -e .
```

The `local` extra adds the *laptop decider*, `nli-deberta`, a zero-shot NLI model that runs on a CPU or a laptop GPU.
It needs PyTorch and Transformers:

```bash
pip install -e ".[local]"
```

Alternatively, `make install` creates a virtual environment in `.venv` with the package, the laptop decider and the
development tools.

## Quick start

### Web interface

```bash
make live
```

This creates `.venv` on first use, starts the laptop decider in the background, and opens http://localhost:8765. The
first start downloads the decider's model (1.7 GB). To use recorded decisions only, without the laptop decider, run
`make demo`. Press **Tour** in the header for a guided tour. See [docs/web-interface.md](docs/web-interface.md).

### Python

```python
from decide_sql import DecideSQL

with DecideSQL("vehicles", decider="pplx-decider") as db:
    df = db.df("""
        SELECT v.make,
               p_count(decide(c.narrative, 'fire')) AS expected_fires,
               p_var(decide(c.narrative, 'fire')) AS variance,
               count(*) AS complaints
        FROM complaint c JOIN vehicle v USING (vid)
        GROUP BY v.make
        ORDER BY expected_fires DESC
        LIMIT 5
    """)
print(df)
```

```
      make  expected_fires   variance  complaints
0     FORD       20.072018  11.909355        1875
1      KIA       14.933615   3.167627         204
2  HYUNDAI       13.411215   2.039948         297
3      BMW       10.500604   2.256856         215
4   NISSAN        9.836123   2.436249         609
```

`vehicles` is one of the bundled datasets: 5,968 complaints about 300 vehicles from NHTSA. pplx-decider's decisions
on it are recorded for nine predicates such as `fire`, `crash` and `towed`, so the query calls no model. `decide()`
returns the decider's own probability here; [docs/sql.md](docs/sql.md#calibration) shows how to calibrate it.

### Your own data

`DecideSQL` opens any DuckDB database, read-only. A predicate in your own words needs a live decider. Start the laptop
decider in a second terminal:

```bash
decide-sql serve
```

Then use it as the decider, with the shipped `local` configuration that points at it:

```python
with DecideSQL("tickets.duckdb", decider="nli-deberta", config="local") as db:
    print(db.explain("SELECT decide(body, 'the customer was charged incorrectly') FROM ticket"))
    df = db.df("""
        SELECT customer,
               p_any(decide(body, 'the customer was charged incorrectly')) AS p_billing,
               p_count(decide(body, 'the customer reports a bug')) AS expected_bugs
        FROM ticket
        GROUP BY customer
    """)
```

`explain()` lists the decisions a query needs and how many are already stored, without calling a model. The first run
sends each new pair of text and predicate to the decider; later runs read them from the store.

### Command line

```bash
decide-sql sql "SELECT make, p_count(decide(narrative, 'fire')) AS fires FROM complaint JOIN vehicle USING (vid) GROUP BY make ORDER BY fires DESC LIMIT 5"
```

`decide-sql --help` lists the other commands; see [docs/cli.md](docs/cli.md).

## Deciders

A decider is what answers `decide()`. Decisions come from the decision store first, which holds the recorded
decisions in the repository and any live decisions made earlier, and then from the decider's live endpoint, if one is
configured. A decision that is neither stored nor available live is NULL, never a no, and so is an answer that rests
on one.

Decision models are served over one HTTP API, `POST /v1/systemone`, which `decide-sql serve` implements for three
backends:

| Decider | Model | Hardware | Command |
|---|---|---|---|
| `nli-deberta` | DeBERTa-v3 large zero-shot NLI, 435M (MIT) | CPU, CUDA or Apple GPU | `decide-sql serve` |
| `pplx-decider`, `pplx-flash` | pplx-decider v1.2, 26B and 4.5B (Apache-2.0) | one CUDA GPU | `decide-sql serve --backend pplx` |
| `elephant-1` | elephant-1, 9B (MIT) | one CUDA GPU | `decide-sql serve --backend elephant` |

The laptop decider is a zero-shot baseline, not a decision model; it lets you try new predicates on any machine. An
LLM behind an OpenAI-compatible endpoint can also be a decider. Live deciders are listed in small TOML files; see
[docs/deciders.md](docs/deciders.md).

## Datasets

| Dataset | Texts | Source | In the repository |
|---|---|---|---|
| Vehicles | 5,968 complaints about 300 vehicles | NHTSA consumer complaints, 2020–2024 | texts, labels and decisions |
| Movies | 9,800 critic reviews of 500 movies | Rotten Tomatoes reviews on Kaggle | decisions only |
| Products | 9,460 reviews of 1,250 electronics products | Amazon Reviews 2023 | decisions only |

Movies and Products cannot be redistributed. `decide-sql data fetch all` downloads them from their sources (about
300 MB), rebuilds them, and checks every text against the recorded decisions. Details, licenses and citations are in
[docs/datasets.md](docs/datasets.md).

## Documentation

- [Technical report](docs/technical-report.pdf) (PDF): the design of DecideSQL and its evaluation
- [SQL and Python API](docs/sql.md): the functions, deciders, calibration, `explain()` and the decision store
- [Deciders](docs/deciders.md): serving models, configuring endpoints, and the `/v1/systemone` API
- [Datasets](docs/datasets.md): the bundled data, fetching Movies and Products, labels and references
- [Web interface](docs/web-interface.md): the four views, running on a server, Docker
- [Command line](docs/cli.md): every `decide-sql` command

## Contributing

Bug reports and pull requests are welcome, but they may not get a response (see the disclosure below). See
[CONTRIBUTING.md](CONTRIBUTING.md) for the development setup and how to sign off a commit, and
[MAINTAINERS.md](MAINTAINERS.md) for the maintainers. The project follows a [Code of Conduct](CODE_OF_CONDUCT.md).
Please report a security vulnerability privately, as [SECURITY.md](SECURITY.md) describes.

## License

Copyright IBM Corp. 2026. DecideSQL is licensed under the [Apache License 2.0](LICENSE), and each source file carries
an SPDX license header. [NOTICE](NOTICE) lists the third-party components in
this repository and their licenses. The datasets and the model weights keep their own terms; see
[docs/datasets.md](docs/datasets.md) and [docs/deciders.md](docs/deciders.md).

## IBM Public Repository Disclosure

All content in this repository including code has been provided by IBM under the associated open source software
license and IBM is under no obligation to provide enhancements, updates, or support. IBM developers produced this code
as an open source project (not as an IBM product), and IBM makes no assertions as to the level of quality nor security,
and will not be maintaining this code going forward.

## Citation

If you use DecideSQL in your work, please cite the technical report that describes it:

```bibtex
@misc{hassanzadeh2026decidesql,
  author = {Oktie Hassanzadeh and Long Vu and Dharmashankar Subramanian},
  title  = {{DecideSQL}: Probabilistic Semantic Query Processing with Decision Models},
  note   = {Under Submission},
  url    = {https://github.com/decidesql/decide-sql/blob/main/docs/technical-report.pdf},
  year   = {2026}
}
```

DecideBench and the experiments behind the recorded decisions are described in Hassanzadeh, Vu and Subramanian,
*Do Semantic Query Engines Need LLMs? An Experimental Study of Decision Models* (under submission, 2026;
[extended version](https://github.com/decidesql/decide-study/blob/main/docs/paper-extended.pdf)).
