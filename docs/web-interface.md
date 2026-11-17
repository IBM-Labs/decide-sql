# Web interface

The web interface runs DecideSQL on the bundled datasets. It shows the decisions behind each answer, how the answers
change when you switch the decider, the calibration labels or the reference, and which decisions are worth labeling.

## Starting it

From a checkout:

```bash
make live        # with the laptop decider, for predicates without recorded decisions
make demo        # recorded decisions only
```

Both create `.venv` on first use and open http://localhost:8765. With the package installed in an environment of
your own, run `decide-sql demo --live --open` or `decide-sql demo --open` instead. Stop the server with Ctrl+C.

`--live` starts the laptop decider (`decide-sql serve`) in the background, and the light in the header turns green when
it is ready. Add other live deciders with `--config`, for example `decide-sql demo --config local,my-gpu`; see
[deciders.md](deciders.md). Movies and Products appear once they have been fetched with `decide-sql data fetch all`.

## Layout

The bar under the header chooses:

- the **dataset**;
- the **decider** that answers predicates: one of the 18 recorded deciders, a live one, or a decider that is both;
- the **calibration labels** used to map its probabilities: none, 200 of the data's labels, 200 texts from the text
  reference, or, after you fit a map, your labels;
- the **reference** that answers are scored against: the data's own labels, the text reference, or one of its
  variants ([datasets.md](datasets.md#labels-and-references)).

The header has four views and a **Tour** button, which plays every view with captions. The tour skips the steps that
need a dataset you have not fetched or a live decider that is not running.

### Ask

Pick an example query or write your own. **Explain** lists the decisions the query needs, how many are already in
the store, and what all of them would cost on each decider if none were stored ([sql.md](sql.md#explain-and-prefetch)
says when its counts are exact). **Run query** returns the answers with their probabilities and the expected number of
errors. A threshold on the answer probability sets the expected precision of the answer set and a recall estimate,
which are plotted next to the actual ones against the reference; drag it to trade precision for recall. The recall
estimate is the expected number of true answers in the set divided by the expected number in all candidates, a ratio
of expected counts rather than the expected recall. An answer that rests on a missing decision is shown as unknown and
left out of these numbers, and so is an answer the reference has no label for; the errors say how many answers they
cover. Click an answer to see the decisions behind it and what each reference says about every text. This lineage is
every text of the answer, which is right for the example queries with any predicates; for a query with other joins,
filters or grouping, the panel says so and shows none. Ctrl+Enter (⌘+Enter on a Mac) runs the query.

For example, run *Vehicles with a crash complaint but no fire complaint* and open the GMC Terrain 2023. One of its
complaints describes hitting a piece of wood at 2 mph and severe damage to the vehicle. The complaint form says there
was no crash, but both readers of the text say there was. Switching the reference to the text reference changes which
answers count as errors.

To try a predicate of your own, choose the example *Your own predicate, live*, replace the phrase (for instance
`'a child was in the car'` or `'the dealer refused to help'`), and run it. The decisions are new, so they go to a live
decider. If the current decider has no live endpoint, the interface offers the ones that are online. Run the query a
second time and no model is called.

### Your own predicate

This view calibrates a predicate. Draw 20 texts across the decider's probabilities, label them, and fit a Platt map.
The reliability diagram and the answers of a query update without any model call, because every decision is stored.

### Who decides?

The leaderboard ranks 15 deciders (14 on Products), from decision models to open and hosted LLMs, by their answer
error on DecideBench's queries under the chosen calibration labels and reference. The table also includes small
zero-shot and trained models for comparison. The ranking depends on both choices. On Movies, pplx-decider ranks first when it is
calibrated and scored with the critics' verdicts, and last when the same answers are scored against the text
reference.

The panel beside the leaderboard shows a text on which the data's label and the text reference disagree, and asks who
is right. Votes are saved to `$DECIDE_SQL_HOME/votes.jsonl`. The same question is available as a page of its own at
`/vote`, which works on a phone, so that several people can vote at once. `/tally` shows the votes so far, with a QR
code that opens `/vote`.

The interface runs any SQL it is given and can call live deciders, so it listens on this machine only. To let an
audience vote from their phones, add a second listener that serves the vote and the tally and nothing else:

```bash
decide-sql demo --visitor-port 8766
```

Phones open the address that the terminal prints (this machine's address on port 8766), which is also the tally's QR
code. The full interface stays at http://localhost:8765. `--visitor-host` picks the network interface (default
`0.0.0.0`), and `--vote-url` sets the address in the QR code when the machine's own address is not the one phones
reach.

### Label where it matters

Pick a query and a budget of labels. The planner picks the decision whose label most reduces the expected error of
the answer it belongs to, and the chart compares this with labeling the decisions closest to 0.5. A label applies to
every answer whose lineage contains the text. Enter each label yourself, or let the reference supply it; where the
reference has no label, the automatic curves skip the decision, and answers that rest on it are not counted as errors.

## Running on a server

To run the interface on another machine, such as a GPU server, and use it from your laptop, either forward the port
over SSH or listen on the network.

To forward the port over SSH, run `make live` on the server, inside `tmux` or `screen` so that it keeps running after
you log out. Then forward the port from your laptop and open http://localhost:8765:

```bash
ssh -N -L 8765:localhost:8765 user@server
```

To listen on the network, run `make live HOST=0.0.0.0` on the server. The interface has no authentication and runs
any SQL it is given (DuckDB's file access is turned off, but a visitor can still query every dataset, call the live
deciders and delete their stored decisions), so anyone who can reach the port can do the same. Prefer the SSH tunnel;
otherwise keep the port on a trusted network or behind a firewall.

The laptop decider that `--live` starts runs on the server, on its GPU if it has one, at `127.0.0.1:8400`, where only
the server can reach it. The server needs internet access once, to download the model and the datasets.

## Docker

The image serves the interface on recorded decisions, with Vehicles built in:

```bash
docker build -t decide-sql .
docker run -p 127.0.0.1:8765:8765 decide-sql
```

Inside the container the interface listens on all interfaces, so that Docker can forward the port; `127.0.0.1:` in
`-p` publishes it on the host's loopback only. No live decider runs in the container. To use deciders that the
container can reach, mount a configuration and name it:

```bash
docker run -p 127.0.0.1:8765:8765 -v "$PWD/my.toml:/app/my.toml" -e DECIDE_SQL_CONFIG=/app/my.toml decide-sql
```

For voting from phones, publish the visitor listener on a second port, and give the address phones use, since the
container cannot see the host's address:

```bash
docker run -p 127.0.0.1:8765:8765 -p 8766:8766 decide-sql \
  decide-sql demo --host 0.0.0.0 --port 8765 --visitor-port 8766 --vote-url http://HOST-ADDRESS:8766/vote
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `decide-sql: command not found` | Activate the environment (`source .venv/bin/activate`), or use `make live`. |
| `DecideSQL needs Python 3.10 or later` | Name a newer Python: `make live PYTHON=python3.12`. |
| `cannot listen on 127.0.0.1:8765` | Another instance is running. Stop it, or use another port: `make live PORT=8766`. |
| The header says *nli-deberta offline* | Start the laptop decider with `decide-sql serve`, or restart with `decide-sql demo --live`. |
| `the laptop decider needs PyTorch and Transformers` | `pip install -e ".[local]"` |
| Movies or Products is greyed out | `decide-sql data fetch all`, then restart. |
| A new predicate returns no probabilities | The decider has no live endpoint. Pick one marked *live* in the decider menu. |
