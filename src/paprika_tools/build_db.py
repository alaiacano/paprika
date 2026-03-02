"""
paprika-build-db: Build a SQLite database from recipes.json + enriched.json.

Usage:
    paprika-build-db <decoded_dir> [--db <path>]

Run after paprika-enrich. Safe to re-run — uses INSERT OR REPLACE throughout.
"""

import argparse
import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS recipes (
    uid             TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    description     TEXT,
    ingredients     TEXT,
    directions      TEXT,
    notes           TEXT,
    servings        TEXT,
    source_url      TEXT,
    photo_filename  TEXT,
    rating          INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS recipe_meta (
    uid             TEXT PRIMARY KEY REFERENCES recipes(uid),
    course          TEXT,
    cuisine         TEXT,
    meal_types      TEXT,   -- JSON array e.g. '["dinner"]'
    flavor_spicy    INTEGER DEFAULT 0,
    flavor_rich     INTEGER DEFAULT 0,
    flavor_fresh    INTEGER DEFAULT 0,
    flavor_sweet    INTEGER DEFAULT 0,
    flavor_savory   INTEGER DEFAULT 0,
    effort          TEXT,
    total_time_min  INTEGER
);

CREATE TABLE IF NOT EXISTS recipe_ingredients (
    uid         TEXT REFERENCES recipes(uid),
    ingredient  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ri_uid        ON recipe_ingredients(uid);
CREATE INDEX IF NOT EXISTS idx_ri_ingredient ON recipe_ingredients(ingredient);

CREATE TABLE IF NOT EXISTS recipe_proteins (
    uid     TEXT REFERENCES recipes(uid),
    protein TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rp_uid ON recipe_proteins(uid);

CREATE TABLE IF NOT EXISTS recipe_categories (
    uid      TEXT REFERENCES recipes(uid),
    category TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rc_uid ON recipe_categories(uid);

CREATE TABLE IF NOT EXISTS meal_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT NOT NULL,
    meal_type   TEXT NOT NULL,
    uid         TEXT REFERENCES recipes(uid),
    notes       TEXT,
    created_at  TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_log_date ON meal_log(date);

CREATE TABLE IF NOT EXISTS meal_plan (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    week_start   TEXT NOT NULL,
    day_of_week  INTEGER NOT NULL,  -- 0=Mon, 6=Sun
    meal_type    TEXT NOT NULL,
    uid          TEXT REFERENCES recipes(uid),
    UNIQUE(week_start, day_of_week, meal_type)
);
CREATE INDEX IF NOT EXISTS idx_plan_week ON meal_plan(week_start);
"""


def build_db(decoded_dir: Path, db_path: Path) -> None:
    recipes = json.loads((decoded_dir / "recipes.json").read_text(encoding="utf-8"))

    enriched_path = decoded_dir / "enriched.json"
    if enriched_path.exists():
        enriched = {r["uid"]: r for r in json.loads(enriched_path.read_text(encoding="utf-8"))}
    else:
        enriched = {}
        print("Warning: enriched.json not found — run paprika-enrich for full metadata.")

    con = sqlite3.connect(db_path)
    con.executescript(SCHEMA)
    # Migrate existing DBs that predate the rating column
    try:
        con.execute("ALTER TABLE recipes ADD COLUMN rating INTEGER DEFAULT 0")
    except Exception:
        pass

    for recipe in recipes:
        uid = recipe["uid"]

        # ── Base recipe ──────────────────────────────────────────────────────
        con.execute(
            """INSERT OR REPLACE INTO recipes
               (uid, name, description, ingredients, directions, notes,
                servings, source_url, photo_filename, rating)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                uid,
                recipe.get("name", ""),
                recipe.get("description", ""),
                recipe.get("ingredients", ""),
                recipe.get("directions", ""),
                recipe.get("notes", ""),
                recipe.get("servings", ""),
                recipe.get("source_url", ""),
                recipe.get("photo") or f"{uid}.jpg",
                recipe.get("rating") or 0,
            ),
        )

        # ── Categories from Paprika ──────────────────────────────────────────
        con.execute("DELETE FROM recipe_categories WHERE uid=?", (uid,))
        for cat in recipe.get("categories") or []:
            con.execute(
                "INSERT INTO recipe_categories (uid, category) VALUES (?,?)", (uid, cat)
            )

        # ── Enriched metadata ────────────────────────────────────────────────
        if uid in enriched:
            e = enriched[uid]
            fp = e.get("flavor_profile") or {}
            con.execute(
                """INSERT OR REPLACE INTO recipe_meta
                   (uid, course, cuisine, meal_types,
                    flavor_spicy, flavor_rich, flavor_fresh, flavor_sweet, flavor_savory,
                    effort, total_time_min)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    uid,
                    e.get("course"),
                    e.get("cuisine"),
                    json.dumps(e.get("meal_types") or []),
                    fp.get("spicy", 0),
                    fp.get("rich", 0),
                    fp.get("fresh", 0),
                    fp.get("sweet", 0),
                    fp.get("savory", 0),
                    e.get("effort"),
                    e.get("total_time_minutes"),
                ),
            )

            con.execute("DELETE FROM recipe_ingredients WHERE uid=?", (uid,))
            for ing in e.get("key_ingredients") or []:
                con.execute(
                    "INSERT INTO recipe_ingredients (uid, ingredient) VALUES (?,?)",
                    (uid, ing.lower().strip()),
                )

            con.execute("DELETE FROM recipe_proteins WHERE uid=?", (uid,))
            for prot in e.get("proteins") or []:
                con.execute(
                    "INSERT INTO recipe_proteins (uid, protein) VALUES (?,?)",
                    (uid, prot.lower().strip()),
                )

    con.commit()
    con.close()
    print(f"Built {db_path}  ({len(recipes)} recipes, {len(enriched)} enriched)")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build SQLite DB from recipes.json + enriched.json."
    )
    parser.add_argument("decoded_dir", help="Decoded recipe directory")
    parser.add_argument("--db", default=None, help="Output DB path (default: <decoded_dir>/recipes.db)")
    args = parser.parse_args()

    decoded = Path(args.decoded_dir)
    db_path = Path(args.db) if args.db else decoded / "recipes.db"
    build_db(decoded, db_path)


if __name__ == "__main__":
    main()
