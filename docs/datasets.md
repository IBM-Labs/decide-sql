# Datasets

DecideSQL comes with the three datasets of DecideBench, a benchmark of semantic queries over texts that come with
labels their authors entered: complaint-form fields, critic verdicts and star ratings. The repository holds what may
be redistributed: the Vehicles texts, the recorded decisions of 18 deciders on all three datasets, a second reference
to score answers against, and the benchmark's queries. The Movies and Products texts are downloaded from their
sources.

| Dataset | Texts | Source | Named predicates |
|---|---|---|---|
| Vehicles | 5,968 complaints about 300 vehicles | NHTSA consumer complaints, 2020–2024 | `fire`, `crash`, `injury`, `towed`, `police`, `medical`, `brakes`, `airbags`, `steering` |
| Movies | 9,800 critic reviews of 500 movies | Rotten Tomatoes reviews (Kaggle) | `positive` |
| Products | 9,460 reviews of 1,250 electronics products | Amazon Reviews 2023 (McAuley Lab) | `positive`, `negative` |

`decide-sql data status` shows which datasets are ready.

## Tables

Each dataset is a DuckDB database in `$DECIDE_SQL_HOME` (`~/.cache/decide-sql` by default). Vehicles is built from the
repository on first use; Movies and Products are built by `decide-sql data fetch`.

| Dataset | Tables |
|---|---|
| Vehicles | `vehicle(vid, make, model, year, ...)`, `complaint(cid, vid, narrative, g_fire, g_crash, ...)`, `complaint_component(cid, component)`, `tier_s(vid)` |
| Movies | `movie(mid, title, year, director, ...)`, `movie_genre(mid, genre)`, `review(rid, mid, critic, top_critic, text, g_positive, ...)`, `tier_s(mid)` |
| Products | `product(pid, parent_asin, ...)`, `"user"(uid, user_id, ...)`, `review(rid, pid, uid, rating, title, text, g_positive, g_negative, ...)`, `tier_s(pid)` |

Columns that start with `g_` hold the labels that came with the data. `tier_s` lists every vehicle, movie or product;
DecideBench's queries join on it.

## Fetching Movies and Products

```bash
decide-sql data fetch movies      # or products, or all
```

`fetch` builds a dataset in four steps:

1. It downloads the source. Neither download needs an account, and when a location fails or serves a different file,
   `fetch` tries the next one.
2. It checks the download by SHA-256 against the copy that DecideBench used.
3. It rebuilds the tables with DecideBench's builders and random seeds.
4. It checks every text against the hashes in the repository, so that the recorded decisions line up with the texts.

`--source FILE` builds from a copy you already have.

| Dataset | Downloaded from, in order | Checked | Size |
|---|---|---|---|
| Movies | 1. The Kaggle dataset [`andrezaza/clapper-massive-rotten-tomatoes-movies-and-reviews`](https://www.kaggle.com/datasets/andrezaza/clapper-massive-rotten-tomatoes-movies-and-reviews), version 4 (Andrea Villa; Rotten Tomatoes movies and critic reviews, collected on 2023-04-12). 2. SemBench's copy of the same files on Google Drive. | the two CSV files in the archive, since the two archives differ | 159 MB |
| Products | `raw/review_categories/Electronics.jsonl` of [`McAuley-Lab/Amazon-Reviews-2023`](https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023) on Hugging Face, commit `2b6d039ed471f2ba5fd2acb718bf33b0a7e5598e`: the first 250,000 lines, streamed from a 22 GB file | the 250,000 lines | 153 MB |

### Licenses

Neither dataset is redistributed here, and both are used for research. Kaggle lists the Movies dataset as CC0, but its
content was collected from Rotten Tomatoes, and the reviews belong to their critics. The McAuley Lab states no license
for Amazon Reviews 2023 and asks that it be cited. NHTSA publishes its complaints as public data without license
restrictions.

Please cite the sources when you use them:

- **Vehicles:** NHTSA Office of Defects Investigation, consumer complaints (static.nhtsa.gov/odi/ffdd/cmpl/).
- **Movies:** the Kaggle dataset above, and SemBench (Lao et al., 2025), whose Movie scenario uses it.
- **Products:** Hou et al., *Bridging Language and Items for Retrieval and Recommendation*, arXiv:2403.03952 (2024).

## Labels and references

The labels that come with the data are fields that its authors entered:

- **Vehicles:** the complaint form (fire, crash, injury, towed, police, medical) and NHTSA's component codes (brakes,
  airbags, steering).
- **Movies:** the critic's fresh or rotten verdict.
- **Products:** the reviewer's star rating (positive is 4 or 5 stars, negative is 1 or 2).

These labels do not always agree with the text. A complaint can describe a crash that its form does not report, and a
short review may not show the critic's verdict.

The *text reference* records what the text says. Two LLM readers from different vendors (OpenAI and Google) read each
text, and an adjudicator from a third vendor (Anthropic) settles their disagreements. None of them sees the data's
label or any decider's answer. The text reference has a strict variant, a lenient one in which an ambiguous text counts
as yes, and two variants that each leave out one reader. It is shipped next to the data's labels, not in their place.
In the web interface, the **Reference** menu chooses which one answers are scored against.

## Files in `data/`

| File | Contents | Why it may be shipped |
|---|---|---|
| `vehicles/*.parquet` | the Vehicles tables, with the complaint narratives and the complaint-form fields | NHTSA publishes its complaints as public data |
| `movies/items.parquet`, `products/items.parquet` | item identifiers and a SHA-1 prefix of each text | no text |
| `questions.json` | the question of every named predicate | ours |
| `decisions/<dataset>.parquet` | recorded decisions: item, predicate, decider, P(yes), and an answer code (1 yes, 0 no, −1 unparsed, −2 refused) | model outputs, keyed by identifier |
| `references/<dataset>.parquet` | the text reference and its variants; for Vehicles, also the readers' reasons | ours; the reasons for Movies and Products quote the texts, so they are left out |
| `instances/<dataset>.jsonl` | DecideBench's 253 queries | ours |
| `deciders.json` | every decider evaluated on DecideBench: its family, model, and the tokens, latency or price per decision where they were measured | ours |
| `study/leaderboard.csv` | each decider's answer error on DecideBench's queries, averaged over 5 to 25 draws of calibration labels (the `draws` column), with intervals, for each choice of labels and reference | ours |
| `study/cost.csv` | tokens and latency per decision | ours |
