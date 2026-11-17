# Deciders

A decider answers `decide()`. Its decisions come from the decision store when the store has them, which holds the
recorded decisions in the repository and any live decisions made earlier, and from its live endpoint otherwise. This
page covers live deciders: how to serve a model, how to point DecideSQL at it, and the HTTP API that decision models
are served over.

## The laptop decider

`decide-sql serve` runs a zero-shot NLI cross-encoder,
[DeBERTa-v3 large zero-shot v2.0](https://huggingface.co/MoritzLaurer/deberta-v3-large-zeroshot-v2.0), behind the
decider API. It runs on a CPU, a CUDA GPU or an Apple-silicon GPU and needs the `local` extra:

```bash
pip install -e ".[local]"
decide-sql serve
```

The first start downloads the model (1.7 GB). The server listens on `127.0.0.1:8400`, which is where the shipped
`local` configuration points, under the decider name `nli-deberta`. `decide-sql demo --live` starts it together with
the web interface.

The question is rewritten as a statement, and P(yes) is the model's probability that the text entails the statement
rather than contradicts it. This is DecideBench's zero-shot baseline, so live decisions match the recorded ones (for
`fire`, `crash`, `injury` and `towed` on Vehicles) up to rounding. `parity` compares a sample:

```bash
decide-sql parity --decider nli-deberta
```

`--model nli-bart` serves BART-large MNLI instead, and `--device cpu|cuda|mps` overrides the device.

## Decision models on a GPU

The decision models run on their reference runtimes, which need one CUDA GPU:

```bash
# pplx-decider v1.2 or pplx-decider-flash v1.2: install the `pplx_decider` package from the model repository's
# source/ folder (torch >= 2.10 and flash-linear-attention). Flash fits in 24 GB; the 26B model needs 80 GB in BF16.
decide-sql serve --backend pplx --model perplexity-ai/pplx-decider-flash-v1.2 --host 0.0.0.0 --port 8401

# elephant-1: install Base Labs' `qev` runtime (setup.sh in the model repository). About 18 GB in BF16.
decide-sql serve --backend elephant --model baselabs/elephant-1 --host 0.0.0.0 --port 8402
```

Stock vLLM and SGLang releases do not serve these models' attention masks and readout correctly, so use the reference
runtimes. The two wrappers follow the model cards; the test suite does not exercise them.

| Model | Size | License | Model card |
|---|---|---|---|
| pplx-decider-v1.2 | 26B | Apache-2.0 | [perplexity-ai/pplx-decider-v1.2](https://huggingface.co/perplexity-ai/pplx-decider-v1.2) |
| pplx-decider-flash-v1.2 | 4.5B | Apache-2.0 | [perplexity-ai/pplx-decider-flash-v1.2](https://huggingface.co/perplexity-ai/pplx-decider-flash-v1.2) |
| elephant-1 | 9B | MIT | [baselabs/elephant-1](https://huggingface.co/baselabs/elephant-1) |
| DeBERTa-v3 large zero-shot v2.0 | 435M | MIT | [MoritzLaurer/deberta-v3-large-zeroshot-v2.0](https://huggingface.co/MoritzLaurer/deberta-v3-large-zeroshot-v2.0) |

## Configuration

Live deciders are listed in TOML files. Each `[deciders.<name>]` table makes `<name>` a live decider:

```toml
[deciders.pplx-flash]
url = "http://gpu-server:8401"
model = "pplx-decider-flash-v1.2"
batch = true                 # the server has /v1/systemone/batch
chunk = 8                    # requests per batch call
concurrency = 2              # calls in flight
api_key_env = "MY_KEY"       # optional: send the value of $MY_KEY as a bearer token
```

| Key | Default | Meaning |
|---|---|---|
| `url` | | the server's base URL |
| `model` | | the model name sent with each request |
| `batch` | `true` | use `/v1/systemone/batch` |
| `chunk` | `8` | requests per batch call |
| `concurrency` | `2` | calls in flight |
| `timeout` | `600` | seconds per call |
| `retries` | `3` | retries of a failed call, with backoff |
| `api_key_env` | none | the environment variable that holds a bearer token |

To combine a decider's recorded decisions with live ones, give it the name it has in the recorded decisions
(`pplx-decider`, `pplx-flash`, `elephant-1`). Any other name starts with an empty store. The store identifies a decision by
the decider's name, the question and the text only. When you point a name at another model, revision, prompt or
endpoint, or change how requests are packed, give it a new name too, so that its decisions are not mixed with the old
ones ([sql.md](sql.md#the-decision-store)).

Pass a configuration as a file path or by name, with `--config` on the command line, `config=` in Python, or the
`DECIDE_SQL_CONFIG` environment variable. Separate several with commas; `none` turns live deciders off. A name is looked
up first in `$DECIDE_SQL_HOME/configs/` (`~/.cache/decide-sql/configs/` by default), which keeps private endpoints out of
the repository, and then among the shipped configurations:

| Shipped configuration | Deciders |
|---|---|
| `local` | `nli-deberta` at `127.0.0.1:8400` |
| `gpu-server` | `pplx-flash` at `localhost:8401` and `elephant-1` at `localhost:8402`, for the commands above |

For example, copy `src/decide_sql/configs/gpu-server.toml` to `~/.cache/decide-sql/configs/my-gpu.toml`, set its host,
and use it by name:

```bash
decide-sql parity --decider pplx-flash --config my-gpu
decide-sql demo --config local,my-gpu
```

The web interface checks each endpoint every ten seconds and shows the result in its header, so a server started
after the interface is picked up without a restart.

## LLMs as deciders

An LLM behind an OpenAI-compatible chat endpoint, such as OpenAI's API, a vLLM server or a LiteLLM proxy, can be a
decider too:

```toml
[deciders.my-llm]
type = "openai"
url = "http://localhost:4000"        # the base URL; requests go to /v1/chat/completions
model = "gpt-4.1"
api_key_env = "OPENAI_API_KEY"
concurrency = 16
```

| Key | Default | Meaning |
|---|---|---|
| `type` | | `"openai"` |
| `url` | | the base URL |
| `model` | | the model name |
| `api_key_env` | `OPENAI_API_KEY` | the environment variable that holds the API key |
| `concurrency` | `16` | requests in flight |
| `timeout` | `600` | seconds per request |

The LLM is asked each question about each text at temperature 0, and told to end its reply with `FINAL: YES` or
`FINAL: NO` and a `CONFIDENCE` between 50 and 100. P(yes) is the stated confidence of a yes, or one minus the stated
confidence of a no. A reply without a `FINAL` line is retried, then left NULL. The web interface checks the endpoint
with `GET /v1/models`.

## The decider API

Decision models are served over one HTTP API, which `decide-sql serve` implements. Implementing it is enough to plug in
another model.

`POST /v1/systemone` asks yes/no questions about one text. `state` is the text, and each question has an identifier of
the caller's choice. `noul` is the yes/no question type.

```json
{
  "model": "pplx-decider-flash-v1.2",
  "state": "The car caught fire in the garage overnight.",
  "questions": {
    "q0": {"type": "noul", "instructions": "Answer yes if, according to this text, there was a fire, and no otherwise."},
    "q1": {"type": "noul", "instructions": "Answer yes if, according to this text, anyone was injured, and no otherwise."}
  }
}
```

The response holds P(yes) for each question:

```json
{
  "model": "pplx-decider-flash-v1.2",
  "answers": {"q0": {"noul": 0.998}, "q1": {"noul": 0.004}}
}
```

Servers may add other fields, such as token counts in `usage`; DecideSQL reads only `answers`.

`POST /v1/systemone/batch` takes `{"model": ..., "requests": [...]}`, a list of request bodies without `model`, and
returns `{"responses": [...]}` in the same order. `GET /health` returns status 200 when the decider is ready. A
question missing from `answers` is left undecided, and the engine asks for it again on a later query.
