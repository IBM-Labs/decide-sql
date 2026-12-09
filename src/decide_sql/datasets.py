# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""The three domains of DecideBench as DuckDB databases.

    decide-sql data build vehicles            # from the shipped bundle (public domain), no download
    decide-sql data fetch movies [--source movie.zip]
    decide-sql data fetch products [--source Electronics.jsonl]

Vehicles ships with the repository: NHTSA's complaints are a US government work in the public domain. Movies (Rotten
Tomatoes reviews: the Kaggle dataset behind SemBench's Movie scenario) and Products (Amazon Reviews 2023, McAuley Lab)
may not be redistributed, so `fetch` downloads them from their original sources (or reads a local copy), checks them
against the copy DecideBench used, and rebuilds the tier-S tables with DecideBench's builders and seeds. The rebuilt
texts are checked against the bundle's text hashes, so the recorded decisions line up with them exactly.

Each database holds tier S only, the tier with recorded decisions:
    vehicles.duckdb  vehicle, complaint, complaint_component, tier_s
    movies.duckdb    movie, movie_genre, review, tier_s
    products.duckdb  product, "user", review, tier_s
"""

from __future__ import annotations

import hashlib
import http.client
import io
import re
import urllib.request
import zipfile
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from .util import bundle_dir, h, home_dir

# Each source lists its download locations in order; `fetch` keeps the first download that matches DecideBench's copy.
# Movies: Kaggle's archive and SemBench's copy are different zip files with the same two CSV files, so the check is on
# those files (`members`), not on the archive.
SOURCES = {
    "movies": {
        "file": "movie.zip",
        "urls": [
            ("Kaggle", "https://www.kaggle.com/api/v1/datasets/download/"
                       "andrezaza/clapper-massive-rotten-tomatoes-movies-and-reviews?datasetVersionNumber=4"),
            ("SemBench's Google Drive copy", "https://drive.usercontent.google.com/download?"
                                             "id=1WkeXN3V5A6h-D_oeWvv2G_xs2PgzcQu0&export=download&confirm=t"),
        ],
        "page": "the Rotten Tomatoes movies and critic reviews (Kaggle dataset "
                "andrezaza/clapper-massive-rotten-tomatoes-movies-and-reviews, version 4; SemBench's Movie scenario)",
        "members": {
            "rotten_tomatoes_movies.csv": "7a2e0e33d77def8b5da502227d9465a07c4131055c5a4c55d0653e2a490512bf",
            "rotten_tomatoes_movie_reviews.csv": "fce65e53761e807276a16a2f1409da13148450036518323b2b37202142cb322f",
        },
        "size": "159 MB",
        "license": "Kaggle labels it CC0, but its content was scraped from Rotten Tomatoes and the reviews belong to "
                   "their critics; not redistributed here, used for research",
    },
    "products": {
        "file": "electronics_head250k.jsonl",
        "urls": [
            ("Hugging Face", "https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023/resolve/"
                             "2b6d039ed471f2ba5fd2acb718bf33b0a7e5598e/raw/review_categories/Electronics.jsonl"),
        ],
        "page": "Amazon Reviews 2023 (McAuley Lab), raw/review_categories/Electronics.jsonl, first 250,000 lines",
        "sha256": "68528fed721ea793929211c9948fdbfa9692966da86b6666aa1d90026dd81f22",
        "lines": 250_000,
        "size": "153 MB (streamed from a 22 GB file; only the first 250,000 lines are read)",
        "license": "no license stated; distributed by the McAuley Lab, who ask that it be cited (Hou et al., 2024); "
                   "not redistributed here, used for research",
    },
}


def db_path(domain: str) -> Path:
    return home_dir() / f"{domain}.duckdb"


def available(domain: str) -> bool:
    return db_path(domain).exists()


def ensure(domain: str) -> Path:
    """The domain's database, building Vehicles from the bundle on first use."""
    p = db_path(domain)
    if p.exists():
        return p
    if domain == "vehicles":
        return build_vehicles()
    raise FileNotFoundError(f"the {domain} domain is not built yet: run `decide-sql data fetch {domain}` "
                            f"(it downloads {SOURCES[domain]['page']})")


def sha256(path: Path) -> str:
    d = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            d.update(chunk)
    return d.hexdigest()


# ============================================================================================ vehicles


def build_vehicles() -> Path:
    src = bundle_dir() / "vehicles"
    out = db_path("vehicles")
    tmp = out.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    con = duckdb.connect(str(tmp))
    for t in ["vehicle", "complaint", "complaint_component", "tier_s"]:
        con.execute(f"CREATE TABLE {t} AS SELECT * FROM read_parquet('{src / (t + '.parquet')}')")
    con.close()
    tmp.rename(out)
    return out


# ============================================================================================ movies

TIERS_MOVIES = 500
SEED_MOVIES = 20261107
LETTER = {"A": 5, "B": 4, "C": 3, "D": 2, "E": 1, "F": 1}
FRACTION = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*$")


def _score5(raw) -> float | None:
    if not isinstance(raw, str):
        return None
    s = raw.strip().upper()
    m = FRACTION.match(s)
    if m:
        x, y = float(m.group(1)), float(m.group(2))
        if y <= 0 or x > y:
            return None
        return float(min(5, max(1, int(np.ceil(5 * x / y))))) if x > 0 else 1.0
    if s and s[0] in LETTER and len(s) <= 2 and (len(s) == 1 or s[1] in "+-"):
        return float(LETTER[s[0]])
    return None


def build_movies(archive: Path) -> Path:
    """DecideBench's Movies builder, tier S only."""
    z = zipfile.ZipFile(archive)
    m = pd.read_csv(z.open("rotten_tomatoes_movies.csv"), encoding="latin-1")
    r = pd.read_csv(z.open("rotten_tomatoes_movie_reviews.csv"),
                    usecols=["id", "reviewId", "creationDate", "criticName", "isTopCritic", "originalScore",
                             "publicatioName", "reviewText", "scoreSentiment"])
    r = r[r.reviewText.notna() & (r.reviewText.str.len() >= 30) & r.scoreSentiment.isin(["POSITIVE", "NEGATIVE"])]
    r = r.drop_duplicates("reviewId")
    m = m[m.id.isin(r.id)].drop_duplicates("id")
    m["year"] = pd.to_datetime(m.releaseDateTheaters.fillna(m.releaseDateStreaming), errors="coerce").dt.year
    counts = r.groupby("id").size().rename("reviews")
    m = m.merge(counts, left_on="id", right_index=True)
    m = m.sort_values("id").reset_index(drop=True)
    m["mid"] = np.arange(len(m))
    r = r.merge(m[["id", "mid"]], on="id")
    r["g_positive"] = r.scoreSentiment == "POSITIVE"
    r["g_score5"] = r.originalScore.map(_score5)
    genres = (m[["mid", "genre"]].dropna().assign(genre=lambda d: d.genre.str.split(r",\s*")).explode("genre"))
    rng = np.random.default_rng(SEED_MOVIES)
    strata = pd.qcut(m.reviews.rank(method="first"), 5, labels=False)
    ranks = pd.Series(np.empty(len(m)), index=m.index)
    for s in range(5):
        idx = rng.permutation(m.index[strata == s])
        ranks[idx] = np.arange(len(idx)) * 5 + s
    m["tier_rank"] = ranks.values
    tier = set(m.sort_values("tier_rank").mid.head(TIERS_MOVIES))
    m, r, genres = m[m.mid.isin(tier)], r[r.mid.isin(tier)], genres[genres.mid.isin(tier)]
    out = db_path("movies")
    tmp = out.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    con = duckdb.connect(str(tmp))
    con.register("m_df", m)
    con.register("r_df", r)
    con.register("g_df", genres)
    con.execute("""CREATE TABLE movie AS SELECT mid, title, year, rating, director, runtimeMinutes AS runtime,
                   reviews, tier_rank FROM m_df""")
    con.execute("CREATE TABLE movie_genre AS SELECT mid, genre FROM g_df")
    con.execute("""CREATE TABLE review AS SELECT reviewId AS rid, mid, criticName AS critic,
                   publicatioName AS publication, isTopCritic AS top_critic, creationDate AS date,
                   reviewText AS text, g_positive, originalScore AS original_score, g_score5 FROM r_df""")
    con.execute("CREATE TABLE tier_s AS SELECT mid FROM movie ORDER BY tier_rank")
    con.close()
    tmp.rename(out)
    return out


# ============================================================================================ products

TIERS_PRODUCTS = 1250
SEED_PRODUCTS = 20261108
MIN_REVIEWS = 3
AUTO_TITLE = re.compile(r"^\s*(one|two|three|four|five)\s+stars?\s*$", re.I)
TAGS = re.compile(r"<br\s*/?>", re.I)


def _clean(s) -> str:
    if not isinstance(s, str):
        return ""
    return re.sub(r"[ \t]+", " ", TAGS.sub("\n", s)).strip()


def build_products(source: Path) -> Path:
    """DecideBench's Products builder, tier S only."""
    con = duckdb.connect()
    r = con.execute(f"""SELECT parent_asin, asin, user_id, timestamp, rating, title, text AS body, helpful_vote,
                               verified_purchase FROM read_json_auto('{source}')""").df()
    con.close()
    r["title"] = r.title.map(_clean).map(lambda t: "" if AUTO_TITLE.match(t) else t)
    r["body"] = r.body.map(_clean)
    r["text"] = [f"{t}\n{b}" if t else b for t, b in zip(r.title, r.body)]
    r = r[r.text.str.len() >= 30].drop_duplicates(["user_id", "asin", "timestamp", "body"])
    r = r[r.rating.isin([1.0, 2.0, 3.0, 4.0, 5.0])]
    counts = r.groupby("parent_asin").size().rename("reviews")
    p = counts.reset_index().sort_values("parent_asin").reset_index(drop=True)
    p["pid"] = np.arange(len(p))
    u = r.groupby("user_id").size().rename("reviews").reset_index().sort_values("user_id").reset_index(drop=True)
    u["uid"] = np.arange(len(u))
    r = r.merge(p[["parent_asin", "pid"]], on="parent_asin").merge(u[["user_id", "uid"]], on="user_id")
    r = r.sort_values(["pid", "uid", "timestamp"]).reset_index(drop=True)
    r["rid"] = np.arange(len(r))
    r["g_stars"] = r.rating.astype(int)
    r["g_positive"] = r.g_stars >= 4
    r["g_negative"] = r.g_stars <= 2
    r["date"] = pd.to_datetime(r.timestamp, unit="ms")
    rng = np.random.default_rng(SEED_PRODUCTS)
    elig = p[p.reviews >= MIN_REVIEWS]
    strata = pd.qcut(elig.reviews.rank(method="first"), 5, labels=False)
    ranks = pd.Series(np.inf, index=p.index)
    for s in range(5):
        idx = rng.permutation(elig.index[strata == s])
        ranks[idx] = np.arange(len(idx)) * 5 + s
    p["tier_rank"] = ranks.values
    tier = set(p[np.isfinite(p.tier_rank)].sort_values("tier_rank").pid.head(TIERS_PRODUCTS))
    p, r = p[p.pid.isin(tier)], r[r.pid.isin(tier)]
    u = u[u.uid.isin(set(r.uid))]
    out = db_path("products")
    tmp = out.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    con = duckdb.connect(str(tmp))
    con.register("p_df", p)
    con.register("u_df", u)
    con.register("r_df", r)
    con.execute("CREATE TABLE product AS SELECT pid, parent_asin, reviews, tier_rank FROM p_df")
    con.execute("CREATE TABLE \"user\" AS SELECT uid, user_id, reviews FROM u_df")
    con.execute("""CREATE TABLE review AS SELECT rid, pid, uid, asin, verified_purchase AS verified,
                   helpful_vote AS helpful_votes, date, g_stars AS rating, title, body, text, g_positive, g_negative,
                   g_stars FROM r_df""")
    con.execute("CREATE TABLE tier_s AS SELECT pid FROM product ORDER BY tier_rank")
    con.close()
    tmp.rename(out)
    return out


# ============================================================================================ fetch and check


def download(url: str, dest: Path, lines: int | None = None, log=print) -> None:
    """Stream url to dest; with `lines`, stop after that many lines (the Amazon file is 22 GB; we need its head)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "decide-sql"})
    try:
        with urllib.request.urlopen(req) as r, open(tmp, "wb") as f:
            if lines is None:
                total = 0
                for chunk in iter(lambda: r.read(1 << 20), b""):
                    f.write(chunk)
                    total += len(chunk)
                    if total % (20 << 20) < (1 << 20):
                        log(f"  {total / 1e6:.0f} MB")
            else:
                reader = io.BufferedReader(r, 1 << 20)
                for n in range(lines):
                    line = reader.readline()
                    if not line:
                        break
                    f.write(line)
                    if (n + 1) % 50_000 == 0:
                        log(f"  {n + 1:,} lines")
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    tmp.rename(dest)


def _members_differ(archive: Path, members: dict[str, str]) -> str | None:
    """Why the zip archive's members are not DecideBench's (by SHA-256), or None when they are."""
    try:
        z = zipfile.ZipFile(archive)
    except zipfile.BadZipFile:
        return f"{archive}: not a zip archive"
    with z:
        names = set(z.namelist())
        for name, want in members.items():
            if name not in names:
                return f"{archive}: no member {name}"
            d = hashlib.sha256()
            with z.open(name) as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    d.update(chunk)
            if d.hexdigest() != want:
                return f"{archive}: {name} has sha256 {d.hexdigest()}, expected {want}"
    return None


def differs(domain: str, path: Path) -> str | None:
    """Why path is not DecideBench's source for the domain, or None when it is."""
    spec = SOURCES[domain]
    if "members" in spec:
        return _members_differ(path, spec["members"])
    digest = sha256(path)
    if digest != spec["sha256"]:
        return f"{path}: sha256 {digest} does not match the expected source ({spec['sha256']})"
    return None


def download_source(domain: str, dest: Path, log=print) -> None:
    """Download the domain's source to dest from the first of its locations that serves DecideBench's copy."""
    spec = SOURCES[domain]
    log(f"downloading {spec['page']} ({spec['size']}); license: {spec['license']}")
    failures = []
    for name, url in spec["urls"]:
        log(f"  from {name}")
        try:
            download(url, dest, spec.get("lines"), log)
        except (OSError, http.client.HTTPException) as e:
            failures.append(f"{name}: {e}")
            log(f"  {name} failed: {e}")
            continue
        why = differs(domain, dest)
        if why is None:
            return
        dest.unlink()
        failures.append(f"{name}: {why}")
        log(f"  {name} served a different file: {why}")
    raise RuntimeError(f"could not download {spec['page']}:\n  " + "\n  ".join(failures))


def fetch(domain: str, source: Path | None = None, log=print) -> Path:
    if domain == "vehicles":
        return build_vehicles()
    spec = SOURCES[domain]
    if source is None:
        source = home_dir() / "downloads" / spec["file"]
        if not source.exists():
            download_source(domain, source, log)
    why = differs(domain, source)
    if why and domain == "products" and source.name.endswith(".jsonl"):
        # a full Electronics.jsonl: keep its head
        head = home_dir() / "downloads" / spec["file"]
        if source.resolve() != head.resolve():
            head.parent.mkdir(parents=True, exist_ok=True)
            with open(source, "rb") as fi, open(head, "wb") as fo:
                for _ in range(spec["lines"]):
                    line = fi.readline()
                    if not line:
                        break
                    fo.write(line)
            source, why = head, differs(domain, head)
    if why:
        raise ValueError(why)
    log(f"building {domain} from {source}")
    out = build_movies(source) if domain == "movies" else build_products(source)
    ok, msg = check(domain)
    log(msg)
    if not ok:
        raise ValueError(msg)
    return out


def check(domain: str) -> tuple[bool, str]:
    """Do the built texts match the recorded decisions (same item ids, same text hashes)?"""
    ref = pd.read_parquet(bundle_dir() / domain / "items.parquet")
    con = duckdb.connect(str(db_path(domain)), read_only=True)
    key = "mid" if domain == "movies" else "pid"
    it = con.execute(f"SELECT rid AS item_id, text FROM review JOIN tier_s USING ({key}) ORDER BY 1").df()
    con.close()
    got = pd.DataFrame({"item_id": it.item_id.astype(np.int64), "ih_got": it.text.map(h)})
    m = ref.merge(got, on="item_id", how="outer")
    bad = int((m.ih != m.ih_got).sum())
    if bad:
        return False, f"{domain}: {bad} of {len(ref)} texts differ from the recorded decisions' texts"
    return True, f"{domain}: all {len(ref):,} texts match the recorded decisions"
