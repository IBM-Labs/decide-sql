# Contributing to DecideSQL

Bug reports, fixes and new features are welcome, but they may not get a response or a review; see the
[IBM Public Repository Disclosure](README.md#ibm-public-repository-disclosure). For a larger change, consider opening
an issue first to describe the approach before you spend time on it.

Everyone who takes part in the project follows the [Code of Conduct](CODE_OF_CONDUCT.md). Please report a security
vulnerability privately, as [SECURITY.md](SECURITY.md) describes, not in an issue.

## Reporting a bug

Please include what you ran, what you expected and what happened, with the output of `decide-sql --version`, your
Python version and your operating system. For a query, include the SQL, the decider and the configuration you used.

## Development setup

```bash
git clone https://github.com/decidesql/decide-sql.git
cd decide-sql
make install                  # .venv with the package, the laptop decider, pytest and ruff
source .venv/bin/activate
```

Without `make`, create a virtual environment and run `pip install -e ".[dev]"`; add the `local` extra
(`".[dev,local]"`) to work on the laptop decider.

## Tests and style

```bash
make test lint
```

The tests run on the Vehicles data in the repository. They make no model calls and download nothing; please keep it
that way, and add a test with each change to the engine. Lines are limited to 120 characters, and
[ruff](https://docs.astral.sh/ruff/) checks the style. CI runs both on Python 3.10 to 3.13.

## Layout

| Path | Contents |
|---|---|
| `src/decide_sql/engine.py` | `DecideSQL`: the SQL functions and macros, `explain`, `prefetch` |
| `src/decide_sql/store.py` | the decision store |
| `src/decide_sql/deciders.py` | live deciders and their configuration |
| `src/decide_sql/calibration.py` | Platt maps, stratified label draws, calibration error |
| `src/decide_sql/lineage.py` | answers as functions of decisions, and the label planner |
| `src/decide_sql/datasets.py`, `bundle.py` | building the datasets and reading the data bundle |
| `src/decide_sql/serve.py` | `decide-sql serve` |
| `src/decide_sql/cli.py` | the `decide-sql` command |
| `src/decide_sql/demo/` | the web interface: server (`server.py`), application logic (`app.py`), pages (`static/`) |
| `data/` | the data bundle ([docs/datasets.md](docs/datasets.md)) |
| `scripts/` | `dev.sh` (runs `decide-sql` from the checkout without installing it), `build_carbon.sh` (rebuilds the vendored stylesheet) |
| `tests/` | the test suite |

## The web interface

The interface is plain HTML and JavaScript modules served by the package, with no build step. It uses the
[Carbon Design System](https://carbondesignsystem.com) (v11) and the IBM Plex fonts, vendored in
`src/decide_sql/demo/static/vendor/` so that it works offline; `make carbon` rebuilds them and needs Node.js.

The guided tour (`static/tour.js`) drives the interface through `window.DecideSQL`. If you rename or change something it
uses, update the tour and play it (`/?tour=main`) before sending the change.

## Data and endpoints

Never commit texts from Movies or Products, or any file built from them, such as the databases in
`$DECIDE_SQL_HOME`; their licenses do not allow redistribution ([docs/datasets.md](docs/datasets.md)). Keep private
endpoints in a configuration of your own in `$DECIDE_SQL_HOME/configs/`, not in `src/decide_sql/configs/`.

## Pull requests

- Keep a pull request to one topic, and describe the change and how you tested it.
- Make sure `make test lint` passes.
- Sign off each commit under the [Developer Certificate of Origin](https://developercertificate.org/) with
  `git commit -s`, which adds a `Signed-off-by: Your Name <you@example.com>` line. The DCO bot checks every commit of
  a pull request.
- Start each new source file with the copyright and license header that the other files carry, in the file's comment
  syntax:

  ```
  # Copyright IBM Corp. 2026
  # SPDX-License-Identifier: Apache-2.0
  ```

The maintainers listed in [MAINTAINERS.md](MAINTAINERS.md) review and merge pull requests. By contributing, you agree
that your contribution is licensed under the [Apache License 2.0](LICENSE).
