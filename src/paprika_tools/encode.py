"""
paprika-encode: Convert a decoded directory back to a .paprikarecipes file.

Reads:
  <input_dir>/
    recipes.json
    photos/
      <uid>.jpg           — reloaded into photo_data
      <uid>_<n>.jpg       — reloaded into photos[n].data
"""

import argparse
import base64
import gzip
import json
import zipfile
from pathlib import Path


def _restore_photos(recipe: dict, photos_dir: Path) -> dict:
    """
    Re-encode photo files from disk into the recipe dict as base64 blobs,
    mirroring the extraction done by decode._extract_photos.
    """
    uid = recipe["uid"]
    out = dict(recipe)

    # Main thumbnail
    thumb_path = photos_dir / f"{uid}.jpg"
    if thumb_path.exists():
        out["photo_data"] = base64.b64encode(thumb_path.read_bytes()).decode("ascii")
    else:
        out["photo_data"] = None

    # Additional photos array
    if out.get("photos"):
        new_photos = []
        for i, photo in enumerate(out["photos"]):
            photo = dict(photo)
            extra_path = photos_dir / f"{uid}_{i}.jpg"
            if extra_path.exists():
                photo["data"] = base64.b64encode(extra_path.read_bytes()).decode(
                    "ascii"
                )
            else:
                photo["data"] = None
            new_photos.append(photo)
        out["photos"] = new_photos

    return out


def _recipe_to_entry_bytes(recipe: dict) -> bytes:
    """Serialize a recipe dict to gzip-compressed JSON bytes.

    Forward slashes are escaped as \\/ to match Paprika's native serialization.
    Both forms are valid JSON; matching the native form avoids any parser
    surprises on import.
    """
    json_str = json.dumps(recipe, ensure_ascii=False).replace("/", "\\/")
    return gzip.compress(json_str.encode("utf-8"))


def encode(src: Path, dest: Path) -> None:
    """
    Re-encode a decoded directory into a .paprikarecipes file.

    Args:
        src:  Path to the decoded directory (must contain recipes.json).
        dest: Path for the output .paprikarecipes file.
    """
    recipes_path = src / "recipes.json"
    if not recipes_path.exists():
        raise FileNotFoundError(f"recipes.json not found in {src}")

    recipes = json.loads(recipes_path.read_text(encoding="utf-8"))
    photos_dir = src / "photos"

    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for recipe in recipes:
            recipe = _restore_photos(recipe, photos_dir)
            # Use uid as the entry filename to guarantee uniqueness; Paprika
            # reads the JSON content, not the ZIP entry name.
            entry_name = f"{recipe['uid']}.paprikarecipe"
            zf.writestr(entry_name, _recipe_to_entry_bytes(recipe))

    print(f"Encoded {len(recipes)} recipes → {dest}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Convert a decoded paprika directory back to a .paprikarecipes file."
    )
    parser.add_argument("src", help="Path to the decoded directory")
    parser.add_argument(
        "dest",
        nargs="?",
        default="output.paprikarecipes",
        help="Output .paprikarecipes file (default: output.paprikarecipes)",
    )
    args = parser.parse_args()
    encode(Path(args.src), Path(args.dest))


if __name__ == "__main__":
    main()
