"""
paprika-enrich: Enrich recipes with structured metadata via a local Ollama model.

Reads:  <decoded_dir>/recipes.json
Writes: <decoded_dir>/enriched.json

Run once (or re-run to fill gaps — already-enriched recipes are skipped).
Requires Ollama running locally (https://ollama.com).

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

import httpx

SYSTEM = """You are a recipe metadata extractor. Given a recipe name, ingredients, and description,
output ONLY a valid JSON object with exactly these fields:

{
  "meal_types": [...],         // array from ["breakfast","lunch","dinner","snack","dessert"]
  "course": "...",             // one of: main, side, soup, salad, appetizer, dessert, snack, breakfast, drink
  "cuisine": "...",            // e.g. Italian, Mexican, Thai, Indian, Chinese, Japanese, American,
                               //      French, Mediterranean, Middle Eastern, Greek, Korean, Vietnamese, other
                               // use null if unclear
  "key_ingredients": [...],    // 3-6 normalized ingredient names, no quantities or prep notes;
                               // exclude staples (salt, pepper, water, olive oil, onion, garlic, etc) unless truly defining;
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


async def _enrich_one(
    client: httpx.AsyncClient,
    recipe: dict,
    sem: asyncio.Semaphore,
    model: str,
) -> dict | None:
    async with sem:
        prompt = (
            f"Recipe: {recipe['name']}\n\n"
            f"Ingredients:\n{(recipe.get('ingredients') or '').strip()}\n\n"
            f"Description: {(recipe.get('description') or '').strip()}"
        )
        try:
            resp = await client.post(
                "/api/chat",
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": SYSTEM},
                        {"role": "user", "content": prompt},
                    ],
                    "stream": False,
                    "options": {"temperature": 0},
                },
                timeout=120.0,
            )
            resp.raise_for_status()
            text = resp.json()["message"]["content"].strip()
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


async def _run(
    recipes_path: Path,
    enriched_path: Path,
    concurrency: int,
    model: str,
    ollama_url: str,
) -> None:
    recipes = json.loads(recipes_path.read_text(encoding="utf-8"))

    existing: dict[str, dict] = {}
    if enriched_path.exists():
        for r in json.loads(enriched_path.read_text(encoding="utf-8")):
            existing[r["uid"]] = r

    todo = [r for r in recipes if r["uid"] not in existing]
    print(f"{len(existing)} already enriched, {len(todo)} to process")
    print(f"Model: {model}  |  Ollama: {ollama_url}  |  Concurrency: {concurrency}")
    if not todo:
        print("Nothing to do.")
        return

    results = dict(existing)
    done = 0
    lock = asyncio.Lock()

    async with httpx.AsyncClient(base_url=ollama_url) as client:
        # Verify Ollama is reachable and model is available
        try:
            r = await client.get("/api/tags", timeout=5.0)
            r.raise_for_status()
            available = [m["name"] for m in r.json().get("models", [])]
            # model names may include tag e.g. "llama3.2:latest"
            if not any(m == model or m.startswith(model + ":") for m in available):
                print(
                    f"Warning: model '{model}' not found in Ollama. Available: {available}",
                    file=sys.stderr,
                )
                print(f"Run: ollama pull {model}", file=sys.stderr)
        except Exception as exc:
            print(f"Error: cannot reach Ollama at {ollama_url}: {exc}", file=sys.stderr)
            sys.exit(1)

        sem = asyncio.Semaphore(concurrency)

        async def process(recipe: dict) -> None:
            nonlocal done
            data = await _enrich_one(client, recipe, sem, model)
            async with lock:
                if data:
                    results[data["uid"]] = data
                done += 1
                if done % 20 == 0 or done == len(todo):
                    enriched_path.write_text(
                        json.dumps(
                            list(results.values()), indent=2, ensure_ascii=False
                        ),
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
    parser.add_argument(
        "decoded_dir", help="Decoded recipe directory (contains recipes.json)"
    )
    parser.add_argument(
        "--model", default="llama3.2", help="Ollama model name (default: llama3.2)"
    )
    parser.add_argument(
        "--url",
        default="http://localhost:11434",
        help="Ollama base URL (default: http://localhost:11434)",
    )
    parser.add_argument(
        "--concurrency", type=int, default=4, help="Parallel requests (default: 4)"
    )
    args = parser.parse_args()

    decoded = Path(args.decoded_dir)
    if not (decoded / "recipes.json").exists():
        parser.error(f"recipes.json not found in {decoded}")

    asyncio.run(
        _run(
            decoded / "recipes.json",
            decoded / "enriched.json",
            args.concurrency,
            args.model,
            args.url,
        )
    )


if __name__ == "__main__":
    main()
