"""The files in examples/ are fixtures. They must match what the tool writes."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from grok_asset_helper.dialogue import render, validate
from grok_asset_helper.levels import render_json, to_ascii, validate as validate_level, write_level
from grok_asset_helper.pixel import knock_out_background, quantize_gbc

ROOT = Path(__file__).parents[1]
EXAMPLES = ROOT / "examples"
FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _text(name: str) -> str:
    return (EXAMPLES / name).read_text(encoding="utf-8")


def example_coin() -> Image.Image:
    """A drawn disc, not an API image, passed through the Game Boy Color quantizer."""

    image = Image.new("RGBA", (16, 16), (255, 0, 255, 255))
    pixels = image.load()
    for y in range(16):
        for x in range(16):
            dx = x - 7.5
            dy = y - 7.5
            distance = (dx * dx + dy * dy) ** 0.5
            if distance <= 6:
                pixels[x, y] = (214, 170, 40, 255)
            if distance <= 2.2:
                pixels[x, y] = (120, 70, 20, 255)
    return quantize_gbc(knock_out_background(image))


def test_text_examples_match_the_renderers() -> None:
    well = validate("dialogue", _load("well.json"))
    item = validate("item", _load("item.json"))
    quest = validate("quest", _load("quest.json"))
    level = validate_level(_load("cellar.json"), width=6, height=5)
    assert _text("well.json") == render(well, "json")
    assert _text("well.ink") == render(well, "ink")
    assert _text("well.yarn") == render(well, "yarn")
    assert _text("item.json") == render(item, "json")
    assert _text("quest.ink") == render(quest, "ink")
    assert _text("cellar.json") == render_json(level)
    assert _text("cellar.txt") == to_ascii(level)


def test_cellar_map_matches_the_writer(tmp_path: Path) -> None:
    level = validate_level(_load("cellar.json"), width=6, height=5)
    paths = {path.name: path for path in write_level(level, tmp_path / "cellar", tile_size=8)}
    assert paths["cellar.tmj"].read_text(encoding="utf-8") == _text("cellar.tmj")
    assert paths["cellar.tileset.png"].read_bytes() == (EXAMPLES / "cellar.tileset.png").read_bytes()


def test_coin_example_is_the_quantizer_not_a_model_image() -> None:
    fresh = example_coin()
    with Image.open(EXAMPLES / "coin.png") as saved:
        saved_pixels = list(saved.convert("RGBA").get_flattened_data())
    assert saved.size == fresh.size == (16, 16)
    assert saved_pixels == list(fresh.get_flattened_data())
    opaque = {pixel[:3] for pixel in saved_pixels if pixel[3] == 255}
    assert opaque
    assert len(opaque) <= 3
