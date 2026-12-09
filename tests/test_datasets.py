# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""Source checks and download fallback of `decide-sql data fetch`, on small local files (no network)."""

from __future__ import annotations

import hashlib
import os
import tempfile
import zipfile

import pytest

os.environ.setdefault("DECIDE_SQL_HOME", tempfile.mkdtemp(prefix="decide-sql-test-"))

from decide_sql import datasets  # noqa: E402

MOVIES = b"id,title\nm1,A Movie\n"
REVIEWS = b"id,reviewId,reviewText\nm1,1,Good enough to see twice.\n"


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def archive(path, members: dict[str, bytes]):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return path


@pytest.fixture
def movies_spec(monkeypatch):
    spec = {**datasets.SOURCES["movies"],
            "members": {"rotten_tomatoes_movies.csv": sha(MOVIES), "rotten_tomatoes_movie_reviews.csv": sha(REVIEWS)}}
    monkeypatch.setitem(datasets.SOURCES, "movies", spec)
    return spec


def test_movies_archives_are_checked_by_their_members(tmp_path, movies_spec):
    # Kaggle's archive and SemBench's (re-zipped on a Mac, with __MACOSX entries) differ, but hold the same files.
    kaggle = archive(tmp_path / "kaggle.zip", {"rotten_tomatoes_movie_reviews.csv": REVIEWS,
                                               "rotten_tomatoes_movies.csv": MOVIES})
    sembench = archive(tmp_path / "sembench.zip", {"rotten_tomatoes_movies.csv": MOVIES,
                                                   "__MACOSX/._rotten_tomatoes_movies.csv": b"x",
                                                   "rotten_tomatoes_movie_reviews.csv": REVIEWS})
    assert datasets.differs("movies", kaggle) is None
    assert datasets.differs("movies", sembench) is None
    edited = archive(tmp_path / "edited.zip", {"rotten_tomatoes_movies.csv": MOVIES,
                                               "rotten_tomatoes_movie_reviews.csv": REVIEWS + b"m1,2,More.\n"})
    assert "rotten_tomatoes_movie_reviews.csv has sha256" in datasets.differs("movies", edited)
    half = archive(tmp_path / "half.zip", {"rotten_tomatoes_movies.csv": MOVIES})
    assert "no member" in datasets.differs("movies", half)
    (tmp_path / "page.html").write_text("<html>sign in</html>")
    assert "not a zip archive" in datasets.differs("movies", tmp_path / "page.html")


def test_download_falls_back_to_the_next_location(tmp_path, movies_spec):
    good = archive(tmp_path / "good.zip", {"rotten_tomatoes_movies.csv": MOVIES,
                                           "rotten_tomatoes_movie_reviews.csv": REVIEWS})
    wrong = archive(tmp_path / "wrong.zip", {"rotten_tomatoes_movies.csv": b"other"})
    movies_spec["urls"] = [("missing", (tmp_path / "missing.zip").as_uri()),
                           ("wrong", wrong.as_uri()),
                           ("good", good.as_uri())]
    dest = tmp_path / "downloads" / "movie.zip"
    log = []
    datasets.download_source("movies", dest, log.append)
    assert dest.read_bytes() == good.read_bytes()
    assert any("missing failed" in m for m in log) and any("wrong served a different file" in m for m in log)
    assert not list(dest.parent.glob("*.part"))


def test_download_reports_every_failed_location(tmp_path, movies_spec):
    movies_spec["urls"] = [("a", (tmp_path / "a.zip").as_uri()), ("b", (tmp_path / "b.zip").as_uri())]
    dest = tmp_path / "downloads" / "movie.zip"
    with pytest.raises(RuntimeError, match=r"(?s)a: .*b: "):
        datasets.download_source("movies", dest, lambda m: None)
    assert not dest.exists() and not list(dest.parent.glob("*"))


def test_products_head_is_checked_by_sha256(tmp_path, monkeypatch):
    lines = b"".join(b'{"rating": %d.0, "text": "review %d"}\n' % (i % 5 + 1, i) for i in range(10))
    full = tmp_path / "Electronics.jsonl"
    full.write_bytes(lines + b'{"rating": 5.0, "text": "beyond the head"}\n')
    spec = {**datasets.SOURCES["products"], "sha256": sha(lines), "lines": 10, "urls": [("hf", full.as_uri())]}
    monkeypatch.setitem(datasets.SOURCES, "products", spec)
    dest = tmp_path / "downloads" / "electronics_head250k.jsonl"
    datasets.download_source("products", dest, lambda m: None)
    assert dest.read_bytes() == lines
    assert datasets.differs("products", full) is not None


def test_sources_pin_their_versions():
    movies, products = datasets.SOURCES["movies"], datasets.SOURCES["products"]
    assert movies["urls"][0][0] == "Kaggle" and movies["urls"][0][1].endswith("datasetVersionNumber=4")
    assert "/resolve/2b6d039ed471f2ba5fd2acb718bf33b0a7e5598e/" in products["urls"][0][1]
