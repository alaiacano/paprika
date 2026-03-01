"""
paprika-decode: Convert a .paprikarecipes file to a readable directory.

Output layout:
  <output_dir>/
    recipes.json          — array of all recipe objects (no embedded image data)
    photos/
      <uid>.jpg           — main photo_data for each recipe that has one
      <uid>_<n>.jpg       — additional photos from the `photos` array (0-indexed)
"""

import argparse
import base64
import gzip
import json
import zipfile
from pathlib import Path


def _extract_photos(recipe: dict, photos_dir: Path) -> dict:
    """
    Remove base64 image blobs from a recipe dict, write them to disk as JPEG
    files, and return the modified recipe dict.

    Modifies these fields:
      photo_data  -> written to photos/<uid>.jpg, field set to None
      photos[n].data -> written to photos/<uid>_<n>.jpg, field set to None
    """
    uid = recipe["uid"]
    out = dict(recipe)

    # Main thumbnail
    if out.get("photo_data"):
        img_bytes = base64.b64decode(out["photo_data"])
        (photos_dir / f"{uid}.jpg").write_bytes(img_bytes)
        out["photo_data"] = None

    # Additional photos array
    if out.get("photos"):
        new_photos = []
        for i, photo in enumerate(out["photos"]):
            photo = dict(photo)
            if photo.get("data"):
                img_bytes = base64.b64decode(photo["data"])
                (photos_dir / f"{uid}_{i}.jpg").write_bytes(img_bytes)
                photo["data"] = None
            new_photos.append(photo)
        out["photos"] = new_photos

    return out


def decode(src: Path, dest: Path) -> None:
    """
    Decode a .paprikarecipes file into a human-readable directory.

    Args:
        src:  Path to the .paprikarecipes file.
        dest: Path to the output directory (created if absent).
    """
    dest.mkdir(parents=True, exist_ok=True)
    photos_dir = dest / "photos"
    photos_dir.mkdir(exist_ok=True)

    recipes = []
    with zipfile.ZipFile(src, "r") as zf:
        for entry_name in zf.namelist():
            if not entry_name.endswith(".paprikarecipe"):
                continue
            with zf.open(entry_name) as raw:
                recipe = json.loads(gzip.decompress(raw.read()))
            recipe = _extract_photos(recipe, photos_dir)
            recipes.append(recipe)

    recipes.sort(key=lambda r: r.get("name") or "")

    (dest / "recipes.json").write_text(
        json.dumps(recipes, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"Decoded {len(recipes)} recipes → {dest}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Convert a .paprikarecipes export to a readable directory."
    )
    parser.add_argument("src", help="Path to the .paprikarecipes file")
    parser.add_argument(
        "dest",
        nargs="?",
        default="paprika_export",
        help="Output directory (default: paprika_export)",
    )
    args = parser.parse_args()
    decode(Path(args.src), Path(args.dest))


if __name__ == "__main__":
    main()
