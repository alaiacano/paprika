# paprika-tools

Convert [Paprika Recipe Manager](https://www.paprikaapp.com/) exports to and from plain JSON, so recipes can be read, edited, and sent back to Paprika.

## Pipeline

```mermaid
flowchart TD
    A([".paprikarecipes\n(Paprika export)"]) -->|paprika-decode| B

    subgraph files ["Decoded directory"]
        B["recipes.json\n(source of truth for non-editable fields)"]
        C["photos/\n(*.jpg thumbnails)"]
        D["enriched.json\n(cuisine, course, flavor…)"]
        E[("recipes.db\n(SQLite)")]
    end

    B -->|paprika-enrich\nOllama, one-time| D
    B --> E
    D -->|paprika-build-db| E

    E -->|web UI reads| F["Browser\n(browse · plan · edit · log)"]
    F -->|"↓ Export button\n(Save As dialog)"| G

    G["recipes.json\n(save over original)"] -->|paprika-encode| H
    H([".paprikarecipes\n(re-import into Paprika)"])

    style A fill:#c1121f,color:#fff,stroke:none
    style H fill:#c1121f,color:#fff,stroke:none
    style F fill:#fff8f0,stroke:#f4d4a0
    style E fill:#e0f2fe,stroke:#0ea5e9
```

**Key points:**
- `recipes.json` is the source of truth for non-editable fields (photo data, hashes, timestamps). Keep it — don't delete it.
- The DB holds editable fields. The **Export** button merges DB edits back into `recipes.json` format; a Save As dialog lets you choose where to write it.
- `paprika-enrich` and `paprika-build-db` are safe to re-run incrementally.

---

## Quick start

```bash
# 1. Decode your Paprika export
paprika-decode "Export.paprikarecipes" recipes

# 2. Enrich with metadata (one-time; safe to interrupt and resume)
ollama pull qwen2.5:7b
paprika-enrich recipes

# 3. Build the database and start the web app
uv run paprika-build-db recipes
uv run paprika-serve recipes
```

Opens `http://localhost:5000` in your browser.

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

```bash
uv tool install .
```

This makes all CLI tools available anywhere on your system. To upgrade after source changes:

```bash
uv tool install . --reinstall
```

---

## paprika-decode

Converts a `.paprikarecipes` export into a directory of plain files.

```
paprika-decode <src.paprikarecipes> [output_dir]
```

| Argument | Description | Default |
|---|---|---|
| `src` | Path to the `.paprikarecipes` file | *(required)* |
| `dest` | Directory to write output into | `paprika_export` |

**Output layout:**

```
my_recipes/
├── recipes.json       ← all recipes as a JSON array, sorted by name
├── enriched.json      ← written by paprika-enrich
├── recipes.db         ← written by paprika-build-db
└── photos/
    ├── <uid>.jpg      ← thumbnail for recipes that have one
    └── <uid>_0.jpg    ← additional photos (0-indexed per recipe)
```

`recipes.json` contains every recipe with all fields intact **except** that `photo_data` and `photos[].data` are set to `null` — the actual image bytes are in the `photos/` directory instead.

---

## paprika-encode

Converts a decoded directory back into a `.paprikarecipes` file ready to import into Paprika.

```
paprika-encode <input_dir> [output.paprikarecipes]
```

| Argument | Description | Default |
|---|---|---|
| `src` | Path to the decoded directory (must contain `recipes.json`) | *(required)* |
| `dest` | Path for the output `.paprikarecipes` file | `output.paprikarecipes` |

Reads `recipes.json`, re-reads every `photos/<uid>.jpg` from disk, re-encodes as base64, and packs everything into a valid ZIP.

---

## paprika-slim / paprika-fatten

Split `recipes.json` into one YAML file per recipe for text-based editing, then merge back.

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
paprika-enrich <decoded_dir> [--model qwen2.5:7b] [--url http://localhost:11434] [--concurrency 4]
```

**Requires Ollama running locally:**
```bash
ollama pull qwen2.5:7b
paprika-enrich recipes
```

Writes `recipes/enriched.json`. Safe to interrupt and re-run — already-enriched recipes are skipped. Run `paprika-build-db` afterwards to load the new metadata into the database.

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

Starts a local web app for browsing, editing, planning, and logging meals.

```
paprika-serve <decoded_dir> [--port 5000] [--db <path>] [--model <name>] [--ollama-url <url>]
```

```bash
paprika-serve my_recipes
```

Opens `http://localhost:5000`. Requires `recipes.db` built by `paprika-build-db`.

**Features:**

- **Browse** — filter by cuisine, course, meal type, effort, rating, or name search
- **Plan** — weekly grid; click `+` to pick a recipe for any slot; suggestions sidebar scores candidates by ingredient overlap and flavor diversity; 🛒 shopping list for the week (copies as HTML for Apple Notes)
- **History** — log what you actually cooked and when
- **Recipe detail** — photo, metadata badges, rendered markdown for ingredients and directions; press Esc to close
- **Edit mode** — click **Edit** in any recipe modal to open a full-width editor with textareas for all fields; includes **✨ Optimize** for both ingredients and directions — Ollama reformats the content and shows a side-by-side Before/After diff so you can accept or reject before saving
- **Export** — the **↓ Export** button in the nav bar generates a `recipes.json` download (Save As dialog) that merges all DB edits over the original file, ready for `paprika-encode`

### Configuration

`paprika-serve` reads `config.toml` from the directory where you run the command (the project root). CLI flags override config file values.

```toml
[ollama]
url   = "http://localhost:11434"
model = "qwen2.5:7b"

[serve]
port = 5000
```

### Editing workflow

1. Open any recipe → click **Edit**
2. Edit text fields directly, or click **✨ Optimize** on Ingredients or Directions to let Ollama reformat them — review the diff, then accept or reject
3. Click **Save** — changes are written to the DB immediately
4. When ready to push changes back to Paprika: click **↓ Export** in the nav, save the file over `recipes/recipes.json`, then run `paprika-encode`

### Adding a new recipe

Add the recipe in Paprika, export again, then:

```bash
make decode EXPORT=NewExport.paprikarecipes
make enrich   # incremental — only the new recipe is sent to Ollama
make db       # rebuilds with everything
```

---

## paprika-diff

Side-by-side diff viewer for comparing two slim directories.

```bash
paprika-diff my_recipes/slim my_recipes/slim-edited
```

Opens a browser with a scrollable recipe list on the left (changed recipes highlighted) and a field-level diff on the right.

---

## Makefile

```bash
make all EXPORT=MyExport.paprikarecipes   # decode + enrich + build db
make serve                                 # start web app
```

| Target | What it does |
|---|---|
| `make decode EXPORT=...` | Decode `.paprikarecipes` → `recipes.json` + `photos/` |
| `make enrich` | Run Ollama enrichment (incremental) |
| `make db` | Build `recipes.db` from `recipes.json` + `enriched.json` |
| `make all EXPORT=...` | All three steps in order |
| `make serve` | Start the web app |
| `make slim` | Split into per-recipe YAML files |
| `make clean` | Remove `enriched.json` + `recipes.db` (keeps source files) |

Override defaults with `DIR=my_recipes MODEL=qwen2.5:7b PORT=8080`.

---

## Development

```bash
# Run tests
uv run pytest tests/ -v

# Reinstall tools after source changes
uv tool install . --reinstall
```
