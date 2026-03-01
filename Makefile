# Paprika preprocessing pipeline
#
# Usage:
#   make decode EXPORT=MyExport.paprikarecipes   # step 1: decode export
#   make enrich                                   # step 2: LLM enrichment (slow)
#   make db                                       # step 3: build SQLite DB
#   make all EXPORT=MyExport.paprikarecipes       # all three steps
#   make serve                                    # start the web app
#
# Variables (override on the command line):
#   EXPORT  — path to the .paprikarecipes file (required for decode)
#   DIR     — decoded recipe directory           (default: recipes)
#   MODEL   — Ollama model for enrichment        (default: llama3.2)
#   PORT    — port for the web app               (default: 5000)

EXPORT ?= Export.paprikarecipes
DIR    ?= recipes
MODEL  ?= llama3.2
PORT   ?= 5000

.PHONY: all decode enrich db slim serve clean

# Full pipeline (requires EXPORT to exist)
all: decode enrich db

# ── Step 1: decode ────────────────────────────────────────────────────────────
# .paprikarecipes → recipes.json + photos/
decode:
	uv run paprika-decode "$(EXPORT)" $(DIR)

# ── Step 2: enrich ────────────────────────────────────────────────────────────
# recipes.json → enriched.json  (slow; incremental — safe to interrupt & rerun)
$(DIR)/enriched.json: $(DIR)/recipes.json
	uv run paprika-enrich $(DIR) --model $(MODEL)

enrich: $(DIR)/enriched.json

# ── Step 3: build DB ─────────────────────────────────────────────────────────
# recipes.json + enriched.json → recipes.db
$(DIR)/recipes.db: $(DIR)/recipes.json $(DIR)/enriched.json
	uv run paprika-build-db $(DIR)

db: $(DIR)/recipes.db

# ── Serve ─────────────────────────────────────────────────────────────────────
serve: $(DIR)/recipes.db
	uv run paprika-serve $(DIR) --port $(PORT)

# ── Extras ───────────────────────────────────────────────────────────────────
# Split recipes into per-recipe YAML files (for editing, not needed for web UI)
$(DIR)/slim/_metadata.json: $(DIR)/recipes.json
	uv run paprika-slim $(DIR)

slim: $(DIR)/slim/_metadata.json

# Remove derived files only (keeps recipes.json and photos/)
clean:
	rm -f $(DIR)/enriched.json $(DIR)/recipes.db
