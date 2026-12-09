# Copyright IBM Corp. 2026
# SPDX-License-Identifier: Apache-2.0

"""The demo's view of each domain: how to show an item, how to find an answer's lineage, and the example
queries of each view."""

from __future__ import annotations

VEHICLE = "v.make || ' ' || v.model || ' ' || CAST(v.year AS INTEGER)"

CONFIG = {
    "vehicles": {
        "label": "Vehicles",
        "about": "NHTSA complaints filed 2020–2024 about 300 vehicles (5,968 complaints; public domain)",
        "text_noun": "complaint",
        "ctx": f"""SELECT c.cid AS item_id, {VEHICLE} AS ctx FROM complaint c JOIN vehicle v USING (vid)""",
        "lineage": {
            "vid": "SELECT cid AS item_id FROM complaint JOIN tier_s USING (vid) WHERE vid = CAST(? AS BIGINT)",
            "cid": "SELECT CAST(? AS BIGINT) AS item_id",
            "make": "SELECT c.cid AS item_id FROM complaint c JOIN tier_s USING (vid) JOIN vehicle v USING (vid) "
                    "WHERE v.make = ?",
        },
        "answer_label": {"vid": f"SELECT CAST(v.vid AS VARCHAR) AS k, {VEHICLE} AS label FROM vehicle v "
                                "JOIN tier_s USING (vid)"},
        "examples": [
            {"id": "crash-no-fire", "title": "Vehicles with a crash complaint but no fire complaint",
             "sql": f"""SELECT v.vid, {VEHICLE} AS vehicle,
       p_any(decide(c.narrative, 'crash'))
     * p_none(decide(c.narrative, 'fire')) AS p
FROM vehicle v JOIN tier_s USING (vid)
     JOIN complaint c USING (vid)
GROUP BY ALL
ORDER BY p DESC"""},
            {"id": "towed-injury", "title": "Vehicles with a towing complaint and an injury complaint",
             "sql": f"""SELECT v.vid, {VEHICLE} AS vehicle,
       p_any(decide(c.narrative, 'towed'))
     * p_any(decide(c.narrative, 'injury')) AS p
FROM vehicle v JOIN tier_s USING (vid)
     JOIN complaint c USING (vid)
GROUP BY ALL
ORDER BY p DESC"""},
            {"id": "fires-per-make", "title": "Expected number of fire complaints per make, with an interval",
             "sql": """SELECT v.make,
       p_count(decide(c.narrative, 'fire')) AS expected,
       p_var(decide(c.narrative, 'fire')) AS var,
       count(*) AS complaints
FROM complaint c JOIN tier_s USING (vid)
     JOIN vehicle v USING (vid)
GROUP BY v.make
ORDER BY expected DESC"""},
            {"id": "police-brakes", "title": "Vehicles with a brake complaint that was reported to the police",
             "sql": f"""SELECT v.vid, {VEHICLE} AS vehicle,
       p_any(decide(c.narrative, 'brakes')
           * decide(c.narrative, 'police')) AS p
FROM vehicle v JOIN tier_s USING (vid)
     JOIN complaint c USING (vid)
GROUP BY ALL
ORDER BY p DESC"""},
            {"id": "own-predicate", "title": "Your own predicate, live (complaints of 15 vehicles)",
             "live": True,
             "sql": f"""SELECT v.vid, {VEHICLE} AS vehicle,
       p_any(decide(c.narrative,
         'the driver lost power steering')) AS p,
       count(*) AS complaints
FROM (SELECT * FROM vehicle JOIN tier_s USING (vid)
      ORDER BY vid LIMIT 15) v
     JOIN complaint c USING (vid)
GROUP BY ALL
ORDER BY p DESC"""},
        ],
    },
    "movies": {
        "label": "Movies",
        "about": "Rotten Tomatoes critic reviews of 500 movies (9,800 reviews; fetched from Kaggle)",
        "text_noun": "review",
        "ctx": """SELECT r.rid AS item_id, m.title || CASE WHEN r.top_critic THEN ' · top critic ' ELSE ' · ' END
                  || coalesce(r.critic, '') AS ctx FROM review r JOIN movie m USING (mid)""",
        "lineage": {
            "mid": "SELECT rid AS item_id FROM review JOIN tier_s USING (mid) WHERE mid = CAST(? AS BIGINT)",
            "rid": "SELECT CAST(? AS BIGINT) AS item_id",
            "genre": "SELECT r.rid AS item_id FROM review r JOIN tier_s USING (mid) JOIN movie_genre g "
                     "ON g.mid = r.mid WHERE g.genre = ?",
        },
        "answer_label": {"mid": "SELECT CAST(mid AS VARCHAR) AS k, coalesce(title, 'movie ' || mid) "
                                "|| coalesce(' (' || CAST(year AS INTEGER) || ')', '') AS label "
                                "FROM movie JOIN tier_s USING (mid)"},
        "examples": [
            {"id": "top-panned", "title": "Movies a top critic panned and no other critic panned",
             "sql": """SELECT m.mid, m.title,
       p_any(CASE WHEN r.top_critic
                  THEN 1 - decide(r.text, 'positive') ELSE 0 END)
     * p_none(CASE WHEN NOT r.top_critic
                  THEN 1 - decide(r.text, 'positive') ELSE 0 END) AS p
FROM movie m JOIN tier_s USING (mid)
     JOIN review r USING (mid)
GROUP BY ALL
ORDER BY p DESC"""},
            {"id": "top-negative", "title": "Movies with a negative review by a top critic",
             "sql": """SELECT m.mid, m.title,
       p_any(CASE WHEN r.top_critic
                  THEN 1 - decide(r.text, 'positive') ELSE 0 END) AS p
FROM movie m JOIN tier_s USING (mid)
     JOIN review r USING (mid)
GROUP BY ALL
ORDER BY p DESC"""},
            {"id": "genre-share", "title": "Expected number of positive reviews per genre",
             "sql": """SELECT g.genre,
       p_count(decide(r.text, 'positive')) AS expected,
       p_var(decide(r.text, 'positive')) AS var,
       count(*) AS reviews
FROM review r JOIN tier_s USING (mid)
     JOIN movie_genre g ON g.mid = r.mid
GROUP BY g.genre
ORDER BY expected DESC"""},
        ],
    },
    "products": {
        "label": "Products",
        "about": "Amazon reviews of 1,250 electronics products (9,460 reviews; fetched from Amazon Reviews 2023)",
        "text_noun": "review",
        "ctx": """SELECT r.rid AS item_id, p.parent_asin || CASE WHEN r.verified THEN ' · verified' ELSE '' END AS ctx
                  FROM review r JOIN product p USING (pid)""",
        "lineage": {
            "pid": "SELECT rid AS item_id FROM review JOIN tier_s USING (pid) WHERE pid = CAST(? AS BIGINT)",
            "rid": "SELECT CAST(? AS BIGINT) AS item_id",
        },
        "answer_label": {"pid": "SELECT CAST(pid AS VARCHAR) AS k, parent_asin AS label FROM product JOIN tier_s "
                                "USING (pid)"},
        "examples": [
            {"id": "neg-verified", "title": "Products with a negative verified review and no positive review",
             "sql": """SELECT p.pid, p.parent_asin AS product,
       p_any(CASE WHEN r.verified
                  THEN decide(r.text, 'negative') ELSE 0 END)
     * p_none(decide(r.text, 'positive')) AS p
FROM product p JOIN tier_s USING (pid)
     JOIN review r USING (pid)
GROUP BY ALL
ORDER BY p DESC"""},
            {"id": "positive-count", "title": "Expected number of positive reviews per product",
             "sql": """SELECT p.pid, p.parent_asin AS product,
       p_count(decide(r.text, 'positive')) AS expected,
       p_var(decide(r.text, 'positive')) AS var,
       count(*) AS reviews
FROM product p JOIN tier_s USING (pid)
     JOIN review r USING (pid)
GROUP BY ALL
ORDER BY expected DESC"""},
        ],
    },
}

# the reference choices of the top bar
REFERENCES = {
    "data": "the data's own labels",
    "text": "what the text says",
    "lenient": "what the text says (ambiguous = yes)",
    "text_no_openai": "the text, without OpenAI's reader",
    "text_no_google": "the text, without Google's reader",
}
REFERENCE_HELP = {
    "vehicles": "the data's own labels are the complaint form's fields (fire, crash, injury, towed, ...) and NHTSA's "
                "component codes",
    "movies": "the data's own labels are each critic's fresh / rotten verdict",
    "products": "the data's own labels are the reviewer's star rating (positive: 4–5 stars, negative: 1–2)",
}
# label sources for calibration (200 labels per predicate, as in DecideBench)
LABELS = {"none": "none (raw probabilities)", "data": "200 of the data's labels",
          "text": "200 texts read (text reference)"}
