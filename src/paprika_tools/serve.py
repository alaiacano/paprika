"""
paprika-serve: Recipe browser, weekly meal planner, and history log.

Usage:
    paprika-serve <decoded_dir> [--db <path>] [--port 5000]

Requires recipes.db built by paprika-build-db.
"""

import argparse
import json
import math
import sqlite3
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path
from threading import Timer
from typing import Optional

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# ── Module-level state set in main() ────────────────────────────────────────
_db_path: Path = None
_photos_dir: Path = None
_static_dir: Path = Path(__file__).parent / "static"

app = FastAPI(title="Paprika", docs_url=None, redoc_url=None)


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(_db_path)
    con.row_factory = sqlite3.Row
    return con


# ── Static / photos ──────────────────────────────────────────────────────────

@app.get("/", include_in_schema=False)
def root():
    return FileResponse(_static_dir / "index.html")


@app.get("/photos/{filename}", include_in_schema=False)
def photo(filename: str):
    p = _photos_dir / filename
    if p.exists():
        return FileResponse(p)
    raise HTTPException(404)


# ── Metadata ─────────────────────────────────────────────────────────────────

@app.get("/api/meta")
def meta():
    with _db() as con:
        cuisines = [r[0] for r in con.execute(
            "SELECT DISTINCT cuisine FROM recipe_meta WHERE cuisine IS NOT NULL ORDER BY cuisine"
        )]
        courses = [r[0] for r in con.execute(
            "SELECT DISTINCT course FROM recipe_meta WHERE course IS NOT NULL ORDER BY course"
        )]
    return {
        "cuisines": cuisines,
        "courses": courses,
        "meal_types": ["breakfast", "lunch", "dinner", "snack", "dessert"],
        "efforts": ["easy", "medium", "hard"],
    }


# ── Recipes ───────────────────────────────────────────────────────────────────

@app.get("/api/recipes")
def list_recipes(
    meal_type: Optional[str] = None,
    cuisine: Optional[str] = None,
    course: Optional[str] = None,
    effort: Optional[str] = None,
    q: Optional[str] = None,
    ingredient: Optional[str] = None,
    min_rating: Optional[int] = None,
):
    sql = """
        SELECT DISTINCT r.uid, r.name, rm.course, rm.cuisine, rm.meal_types,
               rm.total_time_min, rm.effort, r.photo_filename, r.rating
        FROM recipes r
        LEFT JOIN recipe_meta rm ON r.uid = rm.uid
    """
    joins, where, params = [], [], []

    if ingredient:
        joins.append("JOIN recipe_ingredients ri ON r.uid = ri.uid")
        where.append("ri.ingredient LIKE ?")
        params.append(f"%{ingredient.lower()}%")
    if meal_type:
        where.append("rm.meal_types LIKE ?")
        params.append(f'%"{meal_type}"%')
    if cuisine:
        where.append("rm.cuisine = ?")
        params.append(cuisine)
    if course:
        where.append("rm.course = ?")
        params.append(course)
    if effort:
        where.append("rm.effort = ?")
        params.append(effort)
    if q:
        where.append("r.name LIKE ?")
        params.append(f"%{q}%")
    if min_rating:
        where.append("r.rating >= ?")
        params.append(min_rating)

    if joins:
        sql += " " + " ".join(joins)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY r.name"

    with _db() as con:
        rows = con.execute(sql, params).fetchall()

    return [
        {
            "uid": r["uid"],
            "name": r["name"],
            "course": r["course"],
            "cuisine": r["cuisine"],
            "meal_types": json.loads(r["meal_types"]) if r["meal_types"] else [],
            "total_time_min": r["total_time_min"],
            "effort": r["effort"],
            "photo": r["photo_filename"],
            "rating": r["rating"] or 0,
        }
        for r in rows
    ]


@app.get("/api/recipes/{uid}")
def get_recipe(uid: str):
    with _db() as con:
        row = con.execute(
            """
            SELECT r.uid, r.name, r.description, r.ingredients, r.directions, r.notes,
                   r.servings, r.source_url, r.photo_filename, r.rating,
                   rm.course, rm.cuisine, rm.meal_types,
                   rm.flavor_spicy, rm.flavor_rich, rm.flavor_fresh,
                   rm.flavor_sweet, rm.flavor_savory,
                   rm.effort, rm.total_time_min,
                   GROUP_CONCAT(DISTINCT ri.ingredient) AS key_ingredients,
                   GROUP_CONCAT(DISTINCT rp.protein)    AS proteins,
                   GROUP_CONCAT(DISTINCT rc.category)   AS categories
            FROM recipes r
            LEFT JOIN recipe_meta        rm ON r.uid = rm.uid
            LEFT JOIN recipe_ingredients ri ON r.uid = ri.uid
            LEFT JOIN recipe_proteins    rp ON r.uid = rp.uid
            LEFT JOIN recipe_categories  rc ON r.uid = rc.uid
            WHERE r.uid = ?
            GROUP BY r.uid
            """,
            (uid,),
        ).fetchone()
    if not row:
        raise HTTPException(404)
    return {
        "uid": row["uid"],
        "name": row["name"],
        "description": row["description"],
        "ingredients": row["ingredients"],
        "directions": row["directions"],
        "notes": row["notes"],
        "servings": row["servings"],
        "source_url": row["source_url"],
        "photo": row["photo_filename"],
        "course": row["course"],
        "cuisine": row["cuisine"],
        "meal_types": json.loads(row["meal_types"]) if row["meal_types"] else [],
        "flavor_profile": {
            "spicy": row["flavor_spicy"] or 0,
            "rich": row["flavor_rich"] or 0,
            "fresh": row["flavor_fresh"] or 0,
            "sweet": row["flavor_sweet"] or 0,
            "savory": row["flavor_savory"] or 0,
        },
        "effort": row["effort"],
        "total_time_min": row["total_time_min"],
        "key_ingredients": row["key_ingredients"].split(",") if row["key_ingredients"] else [],
        "proteins": row["proteins"].split(",") if row["proteins"] else [],
        "categories": row["categories"].split(",") if row["categories"] else [],
        "rating": row["rating"] or 0,
    }


# ── Suggestions ───────────────────────────────────────────────────────────────

@app.get("/api/suggest")
def suggest(
    planned: str = Query(default=""),
    limit: int = Query(default=12),
):
    planned_uids = [u.strip() for u in planned.split(",") if u.strip()]

    with _db() as con:
        # Collect data for planned recipes
        planned_ingredients: dict[str, set] = {}
        planned_flavors: dict[str, tuple] = {}
        planned_courses: set = set()

        for uid in planned_uids:
            ings = {r[0] for r in con.execute(
                "SELECT ingredient FROM recipe_ingredients WHERE uid=?", (uid,)
            )}
            meta = con.execute(
                """SELECT flavor_spicy, flavor_rich, flavor_fresh,
                          flavor_sweet, flavor_savory, course
                   FROM recipe_meta WHERE uid=?""",
                (uid,),
            ).fetchone()
            planned_ingredients[uid] = ings
            planned_flavors[uid] = tuple(meta[:5]) if meta else (0, 0, 0, 0, 0)
            if meta and meta["course"]:
                planned_courses.add(meta["course"])

        all_planned_ings = set().union(*planned_ingredients.values()) if planned_ingredients else set()

        if planned_flavors:
            flavors = list(planned_flavors.values())
            avg_flavor = tuple(sum(f[i] for f in flavors) / len(flavors) for i in range(5))
        else:
            avg_flavor = (0, 0, 0, 0, 0)

        # Recent meals (14 days) get a penalty
        cutoff = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%d")
        recent_uids = {r[0] for r in con.execute(
            "SELECT DISTINCT uid FROM meal_log WHERE date >= ?", (cutoff,)
        )}

        # All candidates (not already planned)
        exclude = planned_uids if planned_uids else ["__none__"]
        ph = ",".join("?" * len(exclude))
        candidates = con.execute(
            f"""
            SELECT r.uid, r.name, rm.course, rm.cuisine, rm.meal_types,
                   rm.flavor_spicy, rm.flavor_rich, rm.flavor_fresh,
                   rm.flavor_sweet, rm.flavor_savory,
                   GROUP_CONCAT(ri.ingredient, ',') AS ings,
                   r.photo_filename
            FROM recipes r
            LEFT JOIN recipe_meta        rm ON r.uid = rm.uid
            LEFT JOIN recipe_ingredients ri ON r.uid = ri.uid
            WHERE r.uid NOT IN ({ph})
            GROUP BY r.uid
            """,
            exclude,
        ).fetchall()

    scored = []
    for row in candidates:
        uid = row["uid"]
        cand_ings = set(row["ings"].split(",")) if row["ings"] else set()
        cand_flavor = (
            row["flavor_spicy"] or 0, row["flavor_rich"] or 0,
            row["flavor_fresh"] or 0, row["flavor_sweet"] or 0,
            row["flavor_savory"] or 0,
        )

        # Ingredient efficiency: bell curve peaking at ~25% overlap ratio
        if all_planned_ings and cand_ings:
            shared = cand_ings & all_planned_ings
            union = cand_ings | all_planned_ings
            ratio = len(shared) / len(union)
            ing_score = math.exp(-((ratio - 0.25) ** 2) / (2 * 0.15 ** 2))
        else:
            shared = set()
            ing_score = 0.5

        # Flavor diversity: cosine distance from average planned profile
        mag_a = math.sqrt(sum(x ** 2 for x in avg_flavor)) or 1.0
        mag_b = math.sqrt(sum(x ** 2 for x in cand_flavor)) or 1.0
        dot = sum(a * b for a, b in zip(avg_flavor, cand_flavor))
        flavor_score = (1.0 - dot / (mag_a * mag_b)) / 2.0

        course_score = 0.5 if row["course"] in planned_courses else 1.0
        recency_score = 0.0 if uid in recent_uids else 1.0

        total = (
            0.40 * ing_score
            + 0.35 * flavor_score
            + 0.15 * course_score
            + 0.10 * recency_score
        )
        scored.append({
            "uid": uid,
            "name": row["name"],
            "score": round(total, 3),
            "course": row["course"],
            "cuisine": row["cuisine"],
            "meal_types": json.loads(row["meal_types"]) if row["meal_types"] else [],
            "shared_ingredients": sorted(shared),
            "photo": row["photo_filename"],
        })

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:limit]


# ── Meal Plan ─────────────────────────────────────────────────────────────────

class PlanEntry(BaseModel):
    uid: str


@app.get("/api/plan/{week_start}")
def get_plan(week_start: str):
    with _db() as con:
        rows = con.execute(
            """
            SELECT mp.day_of_week, mp.meal_type, mp.uid,
                   r.name, r.photo_filename, rm.cuisine, rm.course
            FROM meal_plan mp
            JOIN recipes r ON mp.uid = r.uid
            LEFT JOIN recipe_meta rm ON mp.uid = rm.uid
            WHERE mp.week_start = ?
            ORDER BY mp.day_of_week, mp.meal_type
            """,
            (week_start,),
        ).fetchall()
    return [
        {
            "day": r["day_of_week"],
            "meal_type": r["meal_type"],
            "uid": r["uid"],
            "name": r["name"],
            "photo": r["photo_filename"],
            "cuisine": r["cuisine"],
            "course": r["course"],
        }
        for r in rows
    ]


@app.put("/api/plan/{week_start}/{day}/{meal_type}")
def set_plan(week_start: str, day: int, meal_type: str, entry: PlanEntry):
    with _db() as con:
        con.execute(
            """INSERT OR REPLACE INTO meal_plan (week_start, day_of_week, meal_type, uid)
               VALUES (?,?,?,?)""",
            (week_start, day, meal_type, entry.uid),
        )
        con.commit()
    return {"ok": True}


@app.delete("/api/plan/{week_start}/{day}/{meal_type}")
def delete_plan(week_start: str, day: int, meal_type: str):
    with _db() as con:
        con.execute(
            "DELETE FROM meal_plan WHERE week_start=? AND day_of_week=? AND meal_type=?",
            (week_start, day, meal_type),
        )
        con.commit()
    return {"ok": True}


# ── Meal Log ──────────────────────────────────────────────────────────────────

class LogEntry(BaseModel):
    date: str
    meal_type: str
    uid: str
    notes: str = ""


@app.get("/api/log")
def get_log(limit: int = 100):
    with _db() as con:
        rows = con.execute(
            """
            SELECT ml.id, ml.date, ml.meal_type, ml.uid, r.name, ml.notes, ml.created_at
            FROM meal_log ml
            JOIN recipes r ON ml.uid = r.uid
            ORDER BY ml.date DESC, ml.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/log")
def add_log(entry: LogEntry):
    with _db() as con:
        cur = con.execute(
            "INSERT INTO meal_log (date, meal_type, uid, notes) VALUES (?,?,?,?)",
            (entry.date, entry.meal_type, entry.uid, entry.notes),
        )
        con.commit()
    return {"id": cur.lastrowid}


@app.delete("/api/log/{log_id}")
def delete_log(log_id: int):
    with _db() as con:
        con.execute("DELETE FROM meal_log WHERE id=?", (log_id,))
        con.commit()
    return {"ok": True}


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    global _db_path, _photos_dir

    parser = argparse.ArgumentParser(description="Paprika recipe web app.")
    parser.add_argument("decoded_dir", help="Decoded recipe directory")
    parser.add_argument("--db", default=None, help="SQLite DB (default: <decoded_dir>/recipes.db)")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    decoded = Path(args.decoded_dir)
    _db_path = Path(args.db) if args.db else decoded / "recipes.db"
    _photos_dir = decoded / "photos"

    if not _db_path.exists():
        parser.error(f"{_db_path} not found — run paprika-build-db first.")

    # Mount photos and static files
    if _photos_dir.exists():
        app.mount("/photos", StaticFiles(directory=_photos_dir), name="photos")
    app.mount("/static", StaticFiles(directory=_static_dir), name="static")

    url = f"http://localhost:{args.port}"
    print(f"Paprika → {url}  (Ctrl-C to stop)")
    Timer(0.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="localhost", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
