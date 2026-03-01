"""
paprika-fatten: Merge slim YAML files + _metadata.json back into recipes.json.

Reads:
  <decoded_dir>/slim/
    _metadata.json
    *.yaml             — one per recipe

Writes:
  <decoded_dir>/recipes.json  — updated, sorted by name (ready for paprika-encode)
"""

import argparse
import json
from pathlib import Path

import yaml


def fatten(decoded_dir: Path) -> None:
    """
    Merge slim/*.yaml + slim/_metadata.json into <decoded_dir>/recipes.json.

    Args:
        decoded_dir: Path to the decoded directory containing a slim/ subdirectory.
    """
    slim_dir = decoded_dir / "slim"
    if not slim_dir.is_dir():
        raise FileNotFoundError(f"slim/ directory not found in {decoded_dir}")

    metadata_path = slim_dir / "_metadata.json"
    if not metadata_path.exists():
        raise FileNotFoundError(f"_metadata.json not found in {slim_dir}")

    metadata: dict[str, dict] = json.loads(metadata_path.read_text(encoding="utf-8"))

    yaml_files = sorted(slim_dir.glob("*.yaml"))
    if not yaml_files:
        raise FileNotFoundError(f"No .yaml files found in {slim_dir}")

    recipes = []
    for yaml_path in yaml_files:
        try:
            editable = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise ValueError(
                f"YAML parse error in {yaml_path.name}: {str(exc).split(chr(10))[0]}\n"
                "The file likely has broken quoting from manual edits.\n"
                "Tip: re-run paprika-slim to regenerate it, then reapply your edits."
            ) from exc
        uid = editable.get("uid")
        if not uid:
            raise ValueError(f"Missing uid in {yaml_path}")
        if uid not in metadata:
            raise ValueError(f"uid {uid!r} from {yaml_path.name} not found in _metadata.json")

        recipe = {}
        # Merge metadata fields first, then editable fields on top
        recipe.update(metadata[uid])
        recipe.update(editable)
        recipes.append(recipe)

    recipes.sort(key=lambda r: r.get("name") or "")

    (decoded_dir / "recipes.json").write_text(
        json.dumps(recipes, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"Fattened {len(recipes)} recipes → {decoded_dir / 'recipes.json'}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Merge slim YAML files back into recipes.json."
    )
    parser.add_argument(
        "decoded_dir",
        help="Path to the decoded directory (must contain slim/)",
    )
    args = parser.parse_args()
    fatten(Path(args.decoded_dir))


if __name__ == "__main__":
    main()
