"""
paprika-enrich: Enrich recipes with structured metadata via Claude Haiku.

Reads:  <decoded_dir>/recipes.json
Writes: <decoded_dir>/enriched.json

Run once (or re-run to fill gaps — already-enriched recipes are skipped).
Requires ANTHROPIC_API_KEY in the environment.

Output schema per recipe:
  uid, meal_types, course, cuisine, key_ingredients, proteins,
  flavor_profile {spicy,rich,fresh,sweet,savory 0-3},
  total_time_minutes, effort
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

import anthropic

SYSTEM = """You are a recipe metadata extractor. Given a recipe name, ingredients, and description,
output ONLY a valid JSON object with exactly these fields:

{
  "meal_types": [...],         // array from ["breakfast","lunch","dinner","snack","dessert"]
  "course": "...",             // one of: main, side, soup, salad, appetizer, dessert, snack, breakfast, drink
  "cuisine": "...",            // e.g. Italian, Mexican, Thai, Indian, Chinese, Japanese, American,
                               //      French, Mediterranean, Middle Eastern, Greek, Korean, Vietnamese, other
                               // use null if unclear
  "key_ingredients": [...],    // 3-6 normalized ingredient names, no quantities or prep notes;
                               // exclude staples (salt, pepper, water, olive oil) unless truly defining;
                               // normalize: "cherry tomatoes" -> "tomatoes", "all-purpose flour" -> "flour"
  "proteins": [...],           // normalized protein sources e.g. ["chicken","tofu","lentils"], or []
  "flavor_profile": {
    "spicy": 0,                // 0-3
    "rich": 0,                 // 0-3 (butter/cream/heavy)
    "fresh": 0,                // 0-3 (bright, citrus, herb-forward)
    "sweet": 0,                // 0-3
    "savory": 0                // 0-3 (umami, deeply flavored)
  },
  "total_time_minutes": null,  // integer or null
  "effort": "easy"             // easy, medium, or hard
}

Output ONLY the JSON object. No explanation, no markdown fences."""


async def _enrich_one(client: anthropic.AsyncAnthropic, recipe: dict, sem: asyncio.Semaphore) -> dict | None:
    async with sem:
        prompt = (
            f"Recipe: {recipe['name']}\n\n"
            f"Ingredients:\n{(recipe.get('ingredients') or '').strip()}\n\n"
            f"Description: {(recipe.get('description') or '').strip()}"
        )
        try:
            msg = await client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=400,
                system=SYSTEM,
                messages=[{"role": "user", "content": prompt}],
            )
            text = msg.content[0].text.strip()
            # Strip accidental markdown code fences
            if text.startswith("```"):
                text = "\n".join(text.split("\n")[1:])
                text = text.rsplit("```", 1)[0]
            data = json.loads(text)
            data["uid"] = recipe["uid"]
            return data
        except Exception as exc:
            print(f"  ✗ {recipe['name']}: {exc}", file=sys.stderr)
            return None


async def _run(recipes_path: Path, enriched_path: Path, concurrency: int) -> None:
    recipes = json.loads(recipes_path.read_text(encoding="utf-8"))

    existing: dict[str, dict] = {}
    if enriched_path.exists():
        for r in json.loads(enriched_path.read_text(encoding="utf-8")):
            existing[r["uid"]] = r

    todo = [r for r in recipes if r["uid"] not in existing]
    print(f"{len(existing)} already enriched, {len(todo)} to process")
    if not todo:
        print("Nothing to do.")
        return

    client = anthropic.AsyncAnthropic()
    sem = asyncio.Semaphore(concurrency)
    results = dict(existing)
    done = 0
    lock = asyncio.Lock()

    async def process(recipe: dict) -> None:
        nonlocal done
        data = await _enrich_one(client, recipe, sem)
        async with lock:
            if data:
                results[data["uid"]] = data
            done += 1
            if done % 20 == 0 or done == len(todo):
                enriched_path.write_text(
                    json.dumps(list(results.values()), indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                print(f"  {done}/{len(todo)} done  ({len(results)} total saved)")

    await asyncio.gather(*[process(r) for r in todo])

    enriched_path.write_text(
        json.dumps(list(results.values()), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"Done. {len(results)} recipes enriched → {enriched_path}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Enrich recipes with LLM-extracted metadata (meal type, cuisine, etc.)."
    )
    parser.add_argument("decoded_dir", help="Decoded recipe directory (contains recipes.json)")
    parser.add_argument("--concurrency", type=int, default=15, help="Parallel API calls (default 15)")
    args = parser.parse_args()

    decoded = Path(args.decoded_dir)
    if not (decoded / "recipes.json").exists():
        parser.error(f"recipes.json not found in {decoded}")

    asyncio.run(_run(decoded / "recipes.json", decoded / "enriched.json", args.concurrency))


if __name__ == "__main__":
    main()
