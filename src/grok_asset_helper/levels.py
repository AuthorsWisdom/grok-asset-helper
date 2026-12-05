"""Room layouts as JSON, an ASCII grid, and a Tiled .tmj map.

The glyph set is fixed so a generated room can be diffed, drawn, and loaded
without a second legend hiding in the prompt. Tiled's JSON map format is
version 1.10, which current Tiled still writes.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from grok_asset_helper.client import Completion, XAIClient
from grok_asset_helper.errors import OutputError, UserError
from grok_asset_helper.pngutil import write_rgba

MIN_SIZE = 4
MAX_SIZE = 64
DEFAULT_WIDTH = 16
DEFAULT_HEIGHT = 12
DEFAULT_TILE_SIZE = 16

# Insertion order is the Tiled tile id order. GID is the index plus one,
# because Tiled reserves 0 for an empty cell.
GLYPHS: dict[str, str] = {
    "#": "wall",
    ".": "floor",
    "D": "door",
    "C": "chest",
    "S": "stairs",
    "~": "water",
    "*": "marker",
}

TILE_COLORS: dict[str, tuple[int, int, int, int]] = {
    "#": (48, 42, 56, 255),
    ".": (214, 186, 132, 255),
    "D": (120, 72, 36, 255),
    "C": (214, 168, 48, 255),
    "S": (96, 112, 140, 255),
    "~": (48, 112, 176, 255),
    "*": (196, 64, 64, 255),
}

_GLYPH_CLASS = "".join(GLYPHS)
_SLUG = re.compile(r"[^A-Za-z0-9]+")

SYSTEM = (
    "You design one top-down room for an original indie game that has not shipped. "
    "Do not copy a published game's layout. Use only these glyphs, one character per cell: "
    "# wall, . floor, D door, C chest, S stairs, ~ water, * a single marker such as where "
    "the player starts. The room must be exactly the requested width and height. "
    "Close the border with walls, and break that border only with a door. "
    "Use at most one * marker. Notes are one sentence about how the room is used."
)


@dataclass(frozen=True)
class Level:
    name: str
    width: int
    height: int
    rows: tuple[str, ...]
    notes: str


def check_dimensions(width: int, height: int, tile_size: int) -> None:
    _check_span("width", width)
    _check_span("height", height)
    if type(tile_size) is not int or not 8 <= tile_size <= 64:
        raise UserError("tile size must be an integer from 8 to 64.")


def schema_for(width: int, height: int) -> tuple[str, dict]:
    row = {
        "type": "string",
        "minLength": width,
        "maxLength": width,
        "pattern": f"^[{_GLYPH_CLASS}]{{{width}}}$",
    }
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["name", "width", "height", "rows", "notes"],
        "properties": {
            "name": {"type": "string", "minLength": 1, "maxLength": 60},
            "width": {"type": "integer", "const": width},
            "height": {"type": "integer", "const": height},
            "rows": {
                "type": "array",
                "minItems": height,
                "maxItems": height,
                "items": row,
            },
            "notes": {"type": "string", "maxLength": 400},
        },
    }
    return "level_layout", schema


def user_prompt(prompt: str, width: int, height: int) -> str:
    text = prompt.strip()
    if not text:
        raise UserError("Give a short prompt. An empty prompt has nothing to design from.")
    return (
        f"Design a room that is {width} cells wide and {height} cells tall.\n{text}"
    )


def generate(
    client: XAIClient,
    prompt: str,
    *,
    width: int,
    height: int,
    model: str,
    effort: str,
    max_output_tokens: int,
    name: str = "",
) -> tuple[Level, Completion]:
    schema_name, schema = schema_for(width, height)
    completion = client.complete_json(
        model=model,
        system=SYSTEM,
        user=user_prompt(prompt, width, height),
        schema_name=schema_name,
        schema=schema,
        effort=effort,
        max_output_tokens=max_output_tokens,
    )
    level = validate(completion.data, width=width, height=height)
    chosen = " ".join(name.split())
    if chosen:
        if len(chosen) > 60:
            raise UserError("name must be 60 characters or fewer.")
        level = Level(chosen, level.width, level.height, level.rows, level.notes)
    return level, completion


def validate(data: object, *, width: int, height: int) -> Level:
    if not isinstance(data, dict):
        raise OutputError("A level must be a JSON object.")
    extra = sorted(set(data) - {"name", "width", "height", "rows", "notes"})
    if extra:
        raise OutputError(f"Level has unexpected fields: {', '.join(extra)}.")
    name = data.get("name")
    if not isinstance(name, str) or not " ".join(name.split()) or len(" ".join(name.split())) > 60:
        raise OutputError("name must be 1 to 60 characters.")
    if data.get("width") != width or data.get("height") != height:
        raise OutputError(f"The room must be {width} by {height} cells.")
    rows = data.get("rows")
    if not isinstance(rows, list) or len(rows) != height:
        raise OutputError(f"The room needs exactly {height} rows.")
    cleaned: list[str] = []
    allowed = set(GLYPHS)
    for index, row in enumerate(rows):
        if not isinstance(row, str) or len(row) != width or any(cell not in allowed for cell in row):
            raise OutputError(
                f"Row {index + 1} must be {width} characters from {''.join(GLYPHS)}."
            )
        cleaned.append(row)
    if sum(row.count("*") for row in cleaned) > 1:
        raise OutputError("A room can have only one * marker.")
    notes = data.get("notes", "")
    if not isinstance(notes, str):
        raise OutputError("notes must be a string.")
    notes = " ".join(notes.split())
    if len(notes) > 400:
        raise OutputError("notes is longer than 400 characters.")
    return Level(" ".join(name.split()), width, height, tuple(cleaned), notes)


def to_json(level: Level) -> dict:
    return {
        "kind": "level",
        "name": level.name,
        "width": level.width,
        "height": level.height,
        "legend": dict(GLYPHS),
        "rows": list(level.rows),
        "notes": level.notes,
    }


def render_json(level: Level) -> str:
    return json.dumps(to_json(level), indent=2, ensure_ascii=False) + "\n"


def to_ascii(level: Level) -> str:
    lines = [f"{level.name} {level.width}x{level.height}"]
    lines.extend(f"{glyph} {label}" for glyph, label in GLYPHS.items())
    lines.append("")
    lines.extend(level.rows)
    if level.notes:
        lines.append("")
        lines.append(level.notes)
    return "\n".join(lines) + "\n"


def to_tiled(level: Level, *, tile_size: int, image_name: str) -> dict:
    """A single-layer orthogonal map. Tile ids follow GLYPHS, and gid 0 is unused."""

    order = list(GLYPHS)
    data: list[int] = []
    for row in level.rows:
        for cell in row:
            data.append(order.index(cell) + 1)
    tiles = [
        {
            "id": index,
            "properties": [
                {"name": "glyph", "type": "string", "value": glyph},
                {"name": "label", "type": "string", "value": GLYPHS[glyph]},
            ],
        }
        for index, glyph in enumerate(order)
    ]
    return {
        "compressionlevel": -1,
        "height": level.height,
        "width": level.width,
        "infinite": False,
        "layers": [
            {
                "data": data,
                "height": level.height,
                "id": 1,
                "name": "ground",
                "opacity": 1,
                "type": "tilelayer",
                "visible": True,
                "width": level.width,
                "x": 0,
                "y": 0,
            }
        ],
        "nextlayerid": 2,
        "nextobjectid": 1,
        "orientation": "orthogonal",
        "properties": [
            {"name": "notes", "type": "string", "value": level.notes},
            {"name": "generator", "type": "string", "value": "grok-asset-helper"},
        ],
        "renderorder": "right-down",
        "tiledversion": "1.11.0",
        "tileheight": tile_size,
        "tilesets": [
            {
                "columns": len(order),
                "firstgid": 1,
                "image": image_name,
                "imageheight": tile_size,
                "imagewidth": tile_size * len(order),
                "margin": 0,
                "name": "legend",
                "spacing": 0,
                "tilecount": len(order),
                "tileheight": tile_size,
                "tiles": tiles,
                "tilewidth": tile_size,
            }
        ],
        "tilewidth": tile_size,
        "type": "map",
        "version": "1.10",
    }


def write_tileset(path: Path, tile_size: int) -> None:
    columns = len(GLYPHS)
    width = columns * tile_size
    pixels = bytearray(width * tile_size * 4)
    for index, glyph in enumerate(GLYPHS):
        color = TILE_COLORS[glyph]
        for y in range(tile_size):
            for x in range(tile_size):
                offset = ((y * width) + (index * tile_size + x)) * 4
                pixels[offset : offset + 4] = bytes(color)
    write_rgba(path, width, tile_size, bytes(pixels))


def slug(name: str) -> str:
    cleaned = _SLUG.sub("-", name).strip("-").lower()
    return cleaned or "level"


def write_level(level: Level, stem: Path, tile_size: int) -> list[Path]:
    stem.parent.mkdir(parents=True, exist_ok=True)
    json_path = stem.with_suffix(".json")
    text_path = stem.with_suffix(".txt")
    tmj_path = stem.with_suffix(".tmj")
    png_path = stem.parent / f"{stem.name}.tileset.png"
    json_path.write_text(render_json(level), encoding="utf-8")
    text_path.write_text(to_ascii(level), encoding="utf-8")
    tiled = to_tiled(level, tile_size=tile_size, image_name=png_path.name)
    tmj_path.write_text(json.dumps(tiled, indent=2) + "\n", encoding="utf-8")
    write_tileset(png_path, tile_size)
    return [json_path, text_path, tmj_path, png_path]


def _check_span(label: str, value: int) -> None:
    if type(value) is not int or not MIN_SIZE <= value <= MAX_SIZE:
        raise UserError(f"{label} must be an integer from {MIN_SIZE} to {MAX_SIZE}.")
