"""
Round-trip tests for paprika_tools.

Tests verify that:
  1. decode() correctly extracts recipe JSON and photo files.
  2. encode() correctly re-packs them into a .paprikarecipes archive.
  3. The full decode → encode → decode cycle is lossless.
"""

import base64
import gzip
import json
import zipfile
from pathlib import Path

import pytest

from paprika_tools.decode import decode
from paprika_tools.encode import encode, _recipe_to_entry_bytes


# ---------------------------------------------------------------------------
# Helpers to build a minimal in-memory .paprikarecipes fixture
# ---------------------------------------------------------------------------

PHOTO_BYTES = bytes(range(256)) * 4  # 1024 fake "JPEG" bytes
PHOTO_B64 = base64.b64encode(PHOTO_BYTES).decode("ascii")

EXTRA_PHOTO_BYTES = bytes(range(255, -1, -1)) * 2  # 512 fake bytes
EXTRA_PHOTO_B64 = base64.b64encode(EXTRA_PHOTO_BYTES).decode("ascii")

RECIPE_WITH_PHOTO = {
    "uid": "AAAA-1111",
    "name": "Test Recipe With Photo",
    "created": "2024-01-01 00:00:00",
    "source": "test",
    "source_url": "https://example.com",
    "image_url": None,
    "photo": "thumb.jpg",
    "photo_large": None,
    "photo_hash": "ABC123",
    "photo_data": PHOTO_B64,
    "photos": [
        {"name": "1", "filename": "extra.jpg", "data": EXTRA_PHOTO_B64}
    ],
    "categories": ["Breakfast"],
    "description": "A tasty test recipe.",
    "ingredients": "1 cup test\n2 tbsp fake",
    "directions": "Mix it all together.",
    "notes": "",
    "prep_time": "5 minutes",
    "cook_time": "10 minutes",
    "total_time": "15 minutes",
    "servings": "2",
    "difficulty": "",
    "rating": 5,
    "nutritional_info": "",
    "hash": "DEADBEEF",
}

RECIPE_NO_PHOTO = {
    "uid": "BBBB-2222",
    "name": "Test Recipe No Photo",
    "created": "2024-02-01 00:00:00",
    "source": "test",
    "source_url": None,
    "image_url": None,
    "photo": None,
    "photo_large": None,
    "photo_hash": None,
    "photo_data": None,
    "photos": [],
    "categories": [],
    "description": "",
    "ingredients": "salt",
    "directions": "Add salt.",
    "notes": "Simple.",
    "prep_time": "",
    "cook_time": "",
    "total_time": "",
    "servings": "",
    "difficulty": "",
    "rating": 0,
    "nutritional_info": "",
    "hash": "CAFEBABE",
}


def _make_paprikarecipes(tmp_path: Path, recipes: list[dict]) -> Path:
    """Build a minimal .paprikarecipes ZIP from a list of recipe dicts."""
    out = tmp_path / "test.paprikarecipes"
    with zipfile.ZipFile(out, "w") as zf:
        for recipe in recipes:
            entry = f"{recipe['name']}.paprikarecipe"
            zf.writestr(entry, _recipe_to_entry_bytes(recipe))
    return out


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestDecode:
    def test_creates_output_structure(self, tmp_path):
        src = _make_paprikarecipes(tmp_path, [RECIPE_WITH_PHOTO, RECIPE_NO_PHOTO])
        dest = tmp_path / "out"
        decode(src, dest)

        assert (dest / "recipes.json").exists()
        assert (dest / "photos").is_dir()

    def test_recipes_json_contains_all_recipes(self, tmp_path):
        src = _make_paprikarecipes(tmp_path, [RECIPE_WITH_PHOTO, RECIPE_NO_PHOTO])
        dest = tmp_path / "out"
        decode(src, dest)

        recipes = json.loads((dest / "recipes.json").read_text())
        uids = {r["uid"] for r in recipes}
        assert uids == {"AAAA-1111", "BBBB-2222"}

    def test_recipes_json_sorted_by_name(self, tmp_path):
        src = _make_paprikarecipes(tmp_path, [RECIPE_WITH_PHOTO, RECIPE_NO_PHOTO])
        dest = tmp_path / "out"
        decode(src, dest)

        recipes = json.loads((dest / "recipes.json").read_text())
        names = [r["name"] for r in recipes]
        assert names == sorted(names)

    def test_photo_data_stripped_from_json(self, tmp_path):
        src = _make_paprikarecipes(tmp_path, [RECIPE_WITH_PHOTO])
        dest = tmp_path / "out"
        decode(src, dest)

        recipes = json.loads((dest / "recipes.json").read_text())
        recipe = next(r for r in recipes if r["uid"] == "AAAA-1111")
        assert recipe["photo_data"] is None

    def test_extra_photo_data_stripped_from_json(self, tmp_path):
        src = _make_paprikarecipes(tmp_path, [RECIPE_WITH_PHOTO])
        dest = tmp_path / "out"
        decode(src, dest)

        recipes = json.loads((dest / "recipes.json").read_text())
        recipe = next(r for r in recipes if r["uid"] == "AAAA-1111")
        assert recipe["photos"][0]["data"] is None

    def test_photo_written_to_disk(self, tmp_path):
        src = _make_paprikarecipes(tmp_path, [RECIPE_WITH_PHOTO])
        dest = tmp_path / "out"
        decode(src, dest)

        photo_file = dest / "photos" / "AAAA-1111.jpg"
        assert photo_file.exists()
        assert photo_file.read_bytes() == PHOTO_BYTES

    def test_extra_photo_written_to_disk(self, tmp_path):
        src = _make_paprikarecipes(tmp_path, [RECIPE_WITH_PHOTO])
        dest = tmp_path / "out"
        decode(src, dest)

        extra_file = dest / "photos" / "AAAA-1111_0.jpg"
        assert extra_file.exists()
        assert extra_file.read_bytes() == EXTRA_PHOTO_BYTES

    def test_no_photo_files_for_recipe_without_photo(self, tmp_path):
        src = _make_paprikarecipes(tmp_path, [RECIPE_NO_PHOTO])
        dest = tmp_path / "out"
        decode(src, dest)

        assert not (dest / "photos" / "BBBB-2222.jpg").exists()

    def test_non_image_fields_preserved(self, tmp_path):
        src = _make_paprikarecipes(tmp_path, [RECIPE_WITH_PHOTO])
        dest = tmp_path / "out"
        decode(src, dest)

        recipes = json.loads((dest / "recipes.json").read_text())
        recipe = next(r for r in recipes if r["uid"] == "AAAA-1111")
        assert recipe["name"] == RECIPE_WITH_PHOTO["name"]
        assert recipe["ingredients"] == RECIPE_WITH_PHOTO["ingredients"]
        assert recipe["directions"] == RECIPE_WITH_PHOTO["directions"]
        assert recipe["categories"] == RECIPE_WITH_PHOTO["categories"]
        assert recipe["rating"] == RECIPE_WITH_PHOTO["rating"]


class TestEncode:
    def _decode_then_encode(self, tmp_path, recipes):
        """Decode recipes to a directory, then encode back to a new file."""
        src = _make_paprikarecipes(tmp_path, recipes)
        decoded_dir = tmp_path / "decoded"
        decode(src, decoded_dir)
        out = tmp_path / "reencoded.paprikarecipes"
        encode(decoded_dir, out)
        return out

    def test_output_is_valid_zip(self, tmp_path):
        out = self._decode_then_encode(tmp_path, [RECIPE_WITH_PHOTO])
        assert zipfile.is_zipfile(out)

    def test_zip_uses_deflate_compression(self, tmp_path):
        """Outer ZIP must use DEFLATE (method 8), matching Paprika's native format."""
        out = self._decode_then_encode(tmp_path, [RECIPE_WITH_PHOTO])
        with zipfile.ZipFile(out) as zf:
            for info in zf.infolist():
                assert info.compress_type == zipfile.ZIP_DEFLATED, (
                    f"Entry {info.filename!r} uses compression method "
                    f"{info.compress_type}, expected DEFLATE (8)"
                )

    def test_output_entries_are_gzipped_json(self, tmp_path):
        out = self._decode_then_encode(tmp_path, [RECIPE_WITH_PHOTO])
        with zipfile.ZipFile(out) as zf:
            for name in zf.namelist():
                with zf.open(name) as f:
                    data = gzip.decompress(f.read())
                recipe = json.loads(data)
                assert "uid" in recipe
                assert "name" in recipe

    def test_json_slashes_are_escaped(self, tmp_path):
        """Forward slashes must be escaped as \\/ to match Paprika's serialization."""
        # Use a recipe with a URL so we know there are slashes to escape.
        out = self._decode_then_encode(tmp_path, [RECIPE_WITH_PHOTO])
        with zipfile.ZipFile(out) as zf:
            entry = zf.namelist()[0]
            with zf.open(entry) as f:
                raw_json = gzip.decompress(f.read())
        # The raw bytes should contain \/ not bare / for URL characters
        assert b"https:\\/" in raw_json, "Expected escaped slashes in JSON output"
        assert b"https://" not in raw_json, "Bare https:// found; slashes not escaped"

    def test_raises_if_recipes_json_missing(self, tmp_path):
        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()
        with pytest.raises(FileNotFoundError):
            encode(empty_dir, tmp_path / "out.paprikarecipes")

    def test_correct_number_of_entries(self, tmp_path):
        out = self._decode_then_encode(tmp_path, [RECIPE_WITH_PHOTO, RECIPE_NO_PHOTO])
        with zipfile.ZipFile(out) as zf:
            assert len(zf.namelist()) == 2


class TestRoundTrip:
    """Verify decode → encode → decode produces identical recipe data."""

    def _full_roundtrip(self, tmp_path, recipes):
        """
        Build .paprikarecipes → decode → encode → decode again.
        Returns (first_decoded_recipes, second_decoded_recipes).
        """
        original = _make_paprikarecipes(tmp_path, recipes)

        dir1 = tmp_path / "decoded1"
        decode(original, dir1)

        reencoded = tmp_path / "reencoded.paprikarecipes"
        encode(dir1, reencoded)

        dir2 = tmp_path / "decoded2"
        decode(reencoded, dir2)

        r1 = {r["uid"]: r for r in json.loads((dir1 / "recipes.json").read_text())}
        r2 = {r["uid"]: r for r in json.loads((dir2 / "recipes.json").read_text())}
        return r1, r2

    def test_same_recipe_uids_after_roundtrip(self, tmp_path):
        r1, r2 = self._full_roundtrip(tmp_path, [RECIPE_WITH_PHOTO, RECIPE_NO_PHOTO])
        assert set(r1.keys()) == set(r2.keys())

    def test_text_fields_identical_after_roundtrip(self, tmp_path):
        r1, r2 = self._full_roundtrip(tmp_path, [RECIPE_WITH_PHOTO, RECIPE_NO_PHOTO])
        for uid in r1:
            for field in ("name", "ingredients", "directions", "notes",
                          "description", "categories", "rating", "source_url"):
                assert r1[uid][field] == r2[uid][field], (
                    f"Field '{field}' differs for uid={uid}"
                )

    def test_photo_data_is_none_in_both_decoded_dirs(self, tmp_path):
        r1, r2 = self._full_roundtrip(tmp_path, [RECIPE_WITH_PHOTO])
        assert r1["AAAA-1111"]["photo_data"] is None
        assert r2["AAAA-1111"]["photo_data"] is None

    def test_photos_on_disk_identical_after_roundtrip(self, tmp_path):
        original = _make_paprikarecipes(tmp_path, [RECIPE_WITH_PHOTO])

        dir1 = tmp_path / "decoded1"
        decode(original, dir1)

        reencoded = tmp_path / "reencoded.paprikarecipes"
        encode(dir1, reencoded)

        dir2 = tmp_path / "decoded2"
        decode(reencoded, dir2)

        for filename in ["AAAA-1111.jpg", "AAAA-1111_0.jpg"]:
            b1 = (dir1 / "photos" / filename).read_bytes()
            b2 = (dir2 / "photos" / filename).read_bytes()
            assert b1 == b2, f"Photo {filename} differs after round-trip"

    def test_photo_data_restored_in_archive(self, tmp_path):
        """The re-encoded archive must have photo_data restored (not None)."""
        original = _make_paprikarecipes(tmp_path, [RECIPE_WITH_PHOTO])
        dir1 = tmp_path / "decoded"
        decode(original, dir1)

        reencoded = tmp_path / "reencoded.paprikarecipes"
        encode(dir1, reencoded)

        with zipfile.ZipFile(reencoded) as zf:
            for name in zf.namelist():
                with zf.open(name) as f:
                    recipe = json.loads(gzip.decompress(f.read()))
                if recipe["uid"] == "AAAA-1111":
                    assert recipe["photo_data"] == PHOTO_B64
                    assert recipe["photos"][0]["data"] == EXTRA_PHOTO_B64
                    break
            else:
                pytest.fail("Recipe AAAA-1111 not found in re-encoded archive")

    def test_recipe_with_no_photo_roundtrip(self, tmp_path):
        """Recipes without photos round-trip cleanly with no errors."""
        original = _make_paprikarecipes(tmp_path, [RECIPE_NO_PHOTO])
        dir1 = tmp_path / "decoded"
        decode(original, dir1)

        reencoded = tmp_path / "reencoded.paprikarecipes"
        encode(dir1, reencoded)

        with zipfile.ZipFile(reencoded) as zf:
            entry = zf.namelist()[0]
            with zf.open(entry) as f:
                recipe = json.loads(gzip.decompress(f.read()))
        assert recipe["uid"] == "BBBB-2222"
        assert recipe["photo_data"] is None
        assert recipe["photos"] == []
