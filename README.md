# paprika-tools

Convert [Paprika Recipe Manager](https://www.paprikaapp.com/) exports to and from plain JSON, so recipes can be read, edited, and sent back to Paprika.

## TL;DR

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

## Development

```bash
# Run tests
uv run pytest tests/ -v

# Reinstall tools after source changes
uv tool install . --reinstall
```
