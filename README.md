# paprika-tools

Convert [Paprika Recipe Manager](https://www.paprikaapp.com/) exports to and from plain JSON, so recipes can be read, edited, and sent back to Paprika.

## TL;DR

**Edit recipes and re-import into Paprika:**

1. In Paprika, export your recipes ("Export All Recipes") — you get a `.paprikarecipes` file.

2. Convert to editable YAML:
   ```bash
   paprika-decode "Export.paprikarecipes" my_recipes
   paprika-slim my_recipes
   ```

3. Edit! Each recipe is a small YAML file in `my_recipes/slim/`. Open any `*.yaml` file and edit the name, description, ingredients, directions, notes, categories, or times.

4. Convert back and import into Paprika:
   ```bash
   paprika-fatten my_recipes
   paprika-encode my_recipes updated.paprikarecipes
   # In Paprika: File → Import → updated.paprikarecipes
   ```

**Browse recipes and plan your week (web app):**

1. Decode your export (same as above), then enrich with metadata using a local [Ollama](https://ollama.com) model:
   ```bash
   ollama pull llama3.2
   paprika-enrich my_recipes
   ```
   This runs once (or resumes if interrupted) and writes `my_recipes/enriched.json` with cuisine, course, flavor profile, and more for each recipe.

2. Build the database and start the web app:
   ```bash
   paprika-build-db my_recipes
   paprika-serve my_recipes
   ```
   Opens your browser at `http://localhost:5000`.

---

## The Paprika format

When you export from Paprika ("Export All Recipes"), it produces a single `.paprikarecipes` file. Despite the custom extension, it is a standard ZIP archive. Inside the ZIP there is one file per recipe, each with a `.paprikarecipe` extension. Each of those is **gzip-compressed JSON**.

```
Export.paprikarecipes          ← ZIP archive
├── Banana Bread.paprikarecipe ← gzip( JSON )
├── Chili.paprikarecipe        ← gzip( JSON )
└── …
```

Each recipe JSON has these fields:

| Field | Type | Notes |
|---|---|---|
| `uid` | string | UUID, unique identifier for the recipe |
| `name` | string | Recipe title |
| `description` | string | Short description |
| `ingredients` | string | Newline-separated ingredient list |
| `directions` | string | Newline-separated step list |
| `notes` | string | Free-form notes |
| `categories` | array | List of category strings |
| `source` | string | Source site name |
| `source_url` | string | URL of the original recipe |
| `image_url` | string | URL of the original photo |
| `prep_time` | string | e.g. `"20 minutes"` |
| `cook_time` | string | |
| `total_time` | string | |
| `servings` | string | |
| `difficulty` | string | |
| `rating` | integer | 0–5 |
| `nutritional_info` | string | |
| `photo` | string | Internal thumbnail filename |
| `photo_large` | string | Internal large-photo filename |
| `photo_hash` | string | Hash of the photo |
| `photo_data` | string | **Base64-encoded JPEG** (thumbnail) |
| `photos` | array | Additional photos, each with a `data` (base64) field |
| `hash` | string | Recipe content hash used by Paprika |
| `created` | string | Creation timestamp |

The `photo_data` field (and the `data` fields inside `photos[]`) are large base64 blobs — they make the JSON hard to read and are not useful for text-based editing. `paprika-decode` extracts them as real image files; `paprika-encode` puts them back.

---

## Installation

From the project directory, install both tools globally with uv:

```bash
uv tool install .
```

This makes `paprika-decode` and `paprika-encode` available anywhere on your system.

To upgrade after editing the source:

```bash
uv tool install . --reinstall
```

---

## paprika-decode

Converts a `.paprikarecipes` export into a human- and agent-readable directory.

```
paprika-decode <src.paprikarecipes> [output_dir]
```

**Arguments**

| Argument | Description | Default |
|---|---|---|
| `src` | Path to the `.paprikarecipes` file | *(required)* |
| `dest` | Directory to write output into | `paprika_export` |

**Example**

```bash
paprika-decode "Export 2026-03-01 All Recipes.paprikarecipes" my_recipes
```

**Output layout**

```
my_recipes/
├── recipes.json       ← all recipes as a JSON array, sorted by name
└── photos/
    ├── <uid>.jpg      ← thumbnail for recipes that have one
    └── <uid>_0.jpg    ← additional photos (0-indexed per recipe)
```

`recipes.json` contains every recipe with all fields intact **except** that `photo_data` and `photos[].data` are set to `null` — the actual image bytes are in the `photos/` directory instead, named by recipe `uid`. All text content (ingredients, directions, notes, etc.) is preserved exactly.

---

## paprika-encode

Converts a decoded directory back into a `.paprikarecipes` file ready to import into Paprika.

```
paprika-encode <input_dir> [output.paprikarecipes]
```

**Arguments**

| Argument | Description | Default |
|---|---|---|
| `src` | Path to the decoded directory (must contain `recipes.json`) | *(required)* |
| `dest` | Path for the output `.paprikarecipes` file | `output.paprikarecipes` |

**Example**

```bash
paprika-encode my_recipes updated.paprikarecipes
```

This reads `my_recipes/recipes.json`, re-reads every `photos/<uid>.jpg` file from disk, re-encodes it as base64, and packs everything into a valid `.paprikarecipes` ZIP. If a photo file is missing (e.g. you deleted it intentionally), `photo_data` is written as `null` for that recipe.

---

## Round-trip workflow

To edit recipes and send them back to Paprika:

```bash
# 1. Decode the export
paprika-decode "Export.paprikarecipes" my_recipes

# 2. Edit my_recipes/recipes.json however you like
#    (fix descriptions, rewrite ingredients, add notes, etc.)

# 3. Re-encode
paprika-encode my_recipes updated.paprikarecipes

# 4. In Paprika: File → Import → updated.paprikarecipes
```

The round-trip is lossless for all text fields and for all images. The only intentional difference between the original archive and the re-encoded one is that ZIP entry filenames use the recipe's `uid` (e.g. `A3F2….paprikarecipe`) instead of the recipe name — Paprika ignores entry names and reads the JSON content.

---

## paprika-slim / paprika-fatten

Split `recipes.json` into one YAML file per recipe for easy editing, then merge back.

```bash
paprika-slim my_recipes      # → my_recipes/slim/*.yaml + slim/_metadata.json
# edit slim/*.yaml files
paprika-fatten my_recipes    # → rewrites my_recipes/recipes.json
```

Each `slim/*.yaml` contains only the editable fields: `name`, `description`, `ingredients`, `directions`, `notes`, `categories`, `servings`, `prep_time`, `cook_time`, `total_time`. Multi-line fields use YAML literal block scalars (`|`) so no escaping is needed.

---

## paprika-enrich

Enriches every recipe with structured metadata (cuisine, course, meal types, flavor profile, effort, total time) using a local [Ollama](https://ollama.com) model.

```
paprika-enrich <decoded_dir> [--model llama3.2] [--url http://localhost:11434] [--concurrency 4]
```

**Requires Ollama running locally with a model pulled:**
```bash
ollama pull llama3.2
paprika-enrich my_recipes
```

Writes `my_recipes/enriched.json`. Safe to interrupt and re-run — already-enriched recipes are skipped. Run `paprika-build-db` afterwards to load the new metadata into the database.

---

## paprika-build-db

Builds a SQLite database from `recipes.json` and `enriched.json`.

```bash
paprika-build-db my_recipes             # writes my_recipes/recipes.db
paprika-build-db my_recipes --db /path/to/custom.db
```

Safe to re-run after adding new recipes or after a fresh `paprika-enrich`.

---

## paprika-serve

Starts a local web app for browsing recipes, planning your week, and logging meals.

```
paprika-serve <decoded_dir> [--port 5000] [--db <path>]
```

```bash
paprika-serve my_recipes
```

Opens `http://localhost:5000` in your browser. Requires `recipes.db` built by `paprika-build-db`.

**Features:**
- **Browse** — filter by cuisine, course, meal type, effort, or name search
- **Plan** — drag recipes onto a weekly grid; a suggestions sidebar scores recipes by ingredient overlap and flavor diversity
- **History** — log what you actually cooked and when

---

## paprika-diff

Side-by-side diff viewer for comparing two slim directories.

```bash
paprika-diff my_recipes/slim my_recipes/slim-edited
```

Opens a browser with a scrollable recipe list on the left (changed recipes are highlighted) and a field-level diff on the right.

---

## Makefile

A `Makefile` is included for the web app preprocessing pipeline.

**First-time setup:**
```bash
make all EXPORT=MyExport.paprikarecipes
make serve
```

**Adding a new recipe:**

Add the recipe in Paprika, export again, then:
```bash
make decode EXPORT=NewExport.paprikarecipes
make enrich   # incremental — only the new recipe is sent to Ollama
make db       # rebuilds with everything
```

**Rebuild the DB after editing `enriched.json` manually:**
```bash
make db
```

**All targets:**

| Target | What it does |
|---|---|
| `make decode EXPORT=...` | Decode `.paprikarecipes` → `recipes.json` + `photos/` |
| `make enrich` | Run Ollama enrichment (incremental, safe to interrupt) |
| `make db` | Build `recipes.db` from `recipes.json` + `enriched.json` |
| `make all EXPORT=...` | All three steps in order |
| `make serve` | Start the web app (builds DB first if needed) |
| `make slim` | Split into per-recipe YAML files (editing workflow) |
| `make clean` | Remove `enriched.json` + `recipes.db` (keeps source files) |

Override defaults with `DIR=my_recipes MODEL=mistral PORT=8080`.

---

## Development

```bash
# Run tests
uv run pytest tests/ -v

# Reinstall tools after source changes
uv tool install . --reinstall
```
