# Command line

The package installs one command, `decide-sql`. `decide-sql --help` and `decide-sql <command> --help` list the options.

| Command | What it does |
|---|---|
| `decide-sql demo` | starts the web interface |
| `decide-sql serve` | serves a decider behind the `/v1/systemone` API |
| `decide-sql data` | shows, fetches and builds the datasets |
| `decide-sql sql` | runs a query and prints the result |
| `decide-sql explain` | prints the decisions a query needs, without calling a model |
| `decide-sql parity` | compares a live decider's decisions with its recorded ones |

Built datasets, downloads and live decisions go to `$DECIDE_SQL_HOME` (`~/.cache/decide-sql` by default). Every command
that uses live deciders takes `--config`: configuration names or TOML paths, separated by commas, or `none` to turn
them off. Without `--config`, a command uses `$DECIDE_SQL_CONFIG` if it is set, and the `local` configuration
otherwise ([deciders.md](deciders.md#configuration)).

## demo

```
decide-sql demo [--live] [--open] [--config CONFIG] [--host HOST] [--port PORT] [--visitor-port PORT]
                [--visitor-host HOST] [--vote-url URL] [--domains DATASET ...]
```

Starts the web interface at http://localhost:8765 ([web-interface.md](web-interface.md)).

| Option | Meaning |
|---|---|
| `--live` | also start the laptop decider in the background, for predicates without recorded decisions |
| `--open` | open the interface in a browser (skipped on a machine without a display) |
| `--config` | the live deciders |
| `--host` | the address the full interface listens on (default: `127.0.0.1`). It runs any SQL: use `0.0.0.0` only inside a container or on a trusted network |
| `--port` | the port (default: 8765) |
| `--visitor-port` | also serve the vote (`/vote`) and the tally (`/tally`), and nothing else, on this port for other devices (default: off) |
| `--visitor-host` | the address of that listener (default: `0.0.0.0`) |
| `--vote-url` | the address phones open, shown as the tally's QR code (default: this machine's address on the visitor port) |
| `--domains` | load only these datasets |

## serve

```
decide-sql serve [--backend nli|pplx|elephant] [--model MODEL] [--name NAME] [--device DEVICE] [--host HOST] [--port PORT]
```

Serves a decider ([deciders.md](deciders.md)). The default is the laptop decider, `nli-deberta`, at
`127.0.0.1:8400`.

| Option | Meaning |
|---|---|
| `--backend` | `nli` (the laptop decider), `pplx` or `elephant` (decision models on their reference runtimes, CUDA only) |
| `--model` | the model to load (defaults: `nli-deberta`, `perplexity-ai/pplx-decider-flash-v1.2`, `baselabs/elephant-1`) |
| `--name` | the decider name in responses |
| `--device` | `cpu`, `cuda` or `mps` (default: the fastest available) |
| `--host`, `--port` | the address to listen on (default: `127.0.0.1:8400`) |

## data

```
decide-sql data status
decide-sql data fetch movies|products|all [--source FILE]
decide-sql data build
```

`status` shows which datasets are ready. `fetch` downloads a dataset from its source and builds it; `--source` builds
from a copy you already have. `build` rebuilds Vehicles from the repository, which otherwise happens on first use.
See [datasets.md](datasets.md).

## sql and explain

```
decide-sql sql "SELECT ..." [--database DATABASE] [--decider DECIDER] [--config CONFIG]
decide-sql explain "SELECT ..." [--database DATABASE] [--decider DECIDER] [--config CONFIG]
```

`sql` prints the result, the time it took, the number of live decisions and the number of missing ones. `explain`
prints, as JSON, the decisions the query needs per question and how many are already stored.

| Option | Meaning |
|---|---|
| `--database` | a dataset (`vehicles`, `movies`, `products`) or the path of a DuckDB database (default: `vehicles`) |
| `--decider` | the decider (default: `pplx-decider`) |
| `--config` | the live deciders |

```bash
decide-sql sql "SELECT decide(body, 'the customer reports a bug') AS p, body FROM ticket ORDER BY p DESC" --database tickets.duckdb --decider nli-deberta
```

## parity

```
decide-sql parity [--decider DECIDER] [--domain DATASET] [--n N] [--config CONFIG]
```

Asks a live decider for a random sample of `N` recorded decisions per predicate (default 100) and prints the largest
and mean differences in P(yes) and the share of identical answers. Use it to check that a newly served model matches
the recorded decisions. The default decider is `nli-deberta`.
