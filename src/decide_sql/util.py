# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""Small helpers shared by the engine, the demo and the model server."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import numpy as np

EPS = 1e-4


def h(s: str) -> str:
    """The key of a text (or question) in the decision store."""
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:20]


def logit(p) -> np.ndarray:
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    return np.log(p / (1 - p))


def sigmoid(z) -> np.ndarray:
    return 1 / (1 + np.exp(-np.asarray(z, float)))


def safe_name(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-._@" else "_" for c in name)


def jsonable(x):
    """numpy and pandas values to plain JSON (NaN and infinities become null)."""
    if isinstance(x, dict):
        return {str(k): jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [jsonable(v) for v in x]
    if isinstance(x, (np.floating, float)):
        return None if not np.isfinite(x) else float(x)
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    if isinstance(x, np.ndarray):
        return jsonable(x.tolist())
    if hasattr(x, "isoformat"):
        return x.isoformat()
    return x


MOJIBAKE = [("â€™", "’"), ("â€˜", "‘"), ("â€œ", "“"), ("â€\x9d", "”"), ("â€", "’"), ("Â ", " ")]


def clean(t: str) -> str:
    """For display only (decisions are keyed by the raw text): undo UTF-8 read as Latin-1 in the sources."""
    if not isinstance(t, str):
        return ""
    if "â" in t or "Â" in t:
        try:
            return t.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    for a, b in MOJIBAKE:
        t = t.replace(a, b)
    return t.replace("\x99", "").replace("\x9c", "").replace("\x9d", "")


def package_root() -> Path:
    return Path(__file__).resolve().parent


def repo_root() -> Path | None:
    """The source checkout, when the package runs from one (it holds data/ with the shipped bundle)."""
    p = Path(__file__).resolve().parents[2]
    return p if (p / "data" / "bundle.json").exists() else None


def bundle_dir() -> Path:
    """Where the shipped bundle lives: $DECIDE_SQL_BUNDLE, else the checkout's data/."""
    env = os.environ.get("DECIDE_SQL_BUNDLE")
    if env:
        return Path(env).expanduser()
    r = repo_root()
    if r is None:
        raise FileNotFoundError("the data bundle was not found: set DECIDE_SQL_BUNDLE to the repository's data/ folder")
    return r / "data"


def home_dir() -> Path:
    """Where built databases, downloads and the decision store go: $DECIDE_SQL_HOME, else ~/.cache/decide-sql."""
    p = Path(os.environ.get("DECIDE_SQL_HOME", "~/.cache/decide-sql")).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p
