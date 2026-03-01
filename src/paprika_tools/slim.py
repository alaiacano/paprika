"""
paprika-slim: Split recipes.json into per-recipe YAML files + a metadata sidecar.

Output layout (inside the decoded dir):
  slim/
    _metadata.json               — non-editable fields, keyed by uid
    artichoke-dip--AB12CD34.yaml — one file per recipe (editable fields only)
    ...

Editable fields written to YAML:
  name, description, ingredients, directions, notes,
  categories, servings, prep_time, cook_time, total_time

Metadata fields written to _metadata.json (keyed by uid):
  uid, created, photo, source_url, photo_hash, source, hash,
  photo_large, photos, photo_data, rating, nutritional_info,
  difficulty, image_url
"""

import argparse
import json
import re
from pathlib import Path

import yaml


# Custom Dumper that writes multi-line strings as literal block scalars (|)
# instead of PyYAML's default single-quoted style.  Literal block scalars need
# no escaping at all — apostrophes, colons, quotes all work as-is — which makes
# the files much safer to hand-edit.
class _BlockDumper(yaml.Dumper):
    pass


def _block_str_representer(dumper, data):
    if "\n" in data:
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")
    return dumper.represent_scalar("tag:yaml.org,2002:str", data)


_BlockDumper.add_representer(str, _block_str_representer)


EDITABLE_FIELDS = [
    "name",
    "description",
    "ingredients",
    "directions",
    "notes",
    "categories",
    "servings",
    "prep_time",
    "cook_time",
    "total_time",
]

METADATA_FIELDS = [
    "uid",
    "created",
    "photo",
    "source_url",
    "photo_hash",
    "source",
    "hash",
    "photo_large",
    "photos",
    "photo_data",
    "rating",
    "nutritional_info",
    "difficulty",
    "image_url",
]


def _slug(name: str) -> str:
    """Convert a recipe name to a filesystem-safe slug."""
    s = name.lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = s.strip("-")
    return s or "recipe"


def _yaml_filename(recipe: dict) -> str:
    """Return the YAML filename for a recipe: <slug>--<uid[:8]>.yaml"""
    uid_short = recipe["uid"].replace("-", "")[:8]
    return f"{_slug(recipe['name'])}--{uid_short}.yaml"


def _to_yaml_dict(recipe: dict) -> dict:
    """Extract editable fields into an ordered dict for YAML output."""
    out = {"uid": recipe["uid"]}  # uid first, read-only marker
    for field in EDITABLE_FIELDS:
        val = recipe.get(field)
        if val is None:
            val = [] if field == "categories" else ""
        out[field] = val
    return out


def slim(decoded_dir: Path) -> None:
    """
    Split <decoded_dir>/recipes.json into slim/*.yaml + slim/_metadata.json.

    Args:
        decoded_dir: Path to the decoded directory (must contain recipes.json).
    """
    recipes_path = decoded_dir / "recipes.json"
    if not recipes_path.exists():
        raise FileNotFoundError(f"recipes.json not found in {decoded_dir}")

    recipes = json.loads(recipes_path.read_text(encoding="utf-8"))

    slim_dir = decoded_dir / "slim"
    slim_dir.mkdir(exist_ok=True)

    metadata: dict[str, dict] = {}

    for recipe in recipes:
        uid = recipe["uid"]

        # Write editable YAML
        yaml_dict = _to_yaml_dict(recipe)
        yaml_path = slim_dir / _yaml_filename(recipe)
        yaml_path.write_text(
            yaml.dump(
                yaml_dict,
                Dumper=_BlockDumper,
                allow_unicode=True,
                default_flow_style=False,
                sort_keys=False,
            ),
            encoding="utf-8",
        )

        # Accumulate metadata
        meta = {f: recipe.get(f) for f in METADATA_FIELDS}
        metadata[uid] = meta

    (slim_dir / "_metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print(f"Slimmed {len(recipes)} recipes → {slim_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Split recipes.json into per-recipe YAML files."
    )
    parser.add_argument(
        "decoded_dir",
        help="Path to the decoded directory (must contain recipes.json)",
    )
    args = parser.parse_args()
    slim(Path(args.decoded_dir))


if __name__ == "__main__":
    main()
