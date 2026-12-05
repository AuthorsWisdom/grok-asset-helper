"""Level JSON, the ASCII grid, and the Tiled map."""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

import pytest

from grok_asset_helper.cli import main
from grok_asset_helper.errors import OutputError, UserError
from grok_asset_helper.levels import (
    GLYPHS,
    TILE_COLORS,
    check_dimensions,
    generate,
    schema_for,
    to_ascii,
    to_tiled,
    validate,
    write_level,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _cellar() -> dict:
    return json.loads((FIXTURES / "cellar.json").read_text(encoding="utf-8"))


def _read_rgba(path: Path) -> tuple[int, int, bytes]:
    """Decode the legend PNG without Pillow, so this check is independent of the writer."""

    data = path.read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    pos = 8
    width = height = 0
    idat = b""
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        tag = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if tag == b"IHDR":
            width, height, bit, color, *_rest = struct.unpack(">IIBBBBB", chunk)
            assert (bit, color) == (8, 6)
        elif tag == b"IDAT":
            idat += chunk
        elif tag == b"IEND":
            break
    raw = zlib.decompress(idat)
    rows = []
    stride = width * 4
    offset = 0
    for _ in range(height):
        assert raw[offset] == 0
        offset += 1
        rows.append(raw[offset : offset + stride])
        offset += stride
    assert offset == len(raw)
    return width, height, b"".join(rows)


def test_fixture_exports_ascii_and_tiled() -> None:
    level = validate(_cellar(), width=6, height=5)
    text = to_ascii(level)
    assert text.splitlines()[0] == "Mill Cellar 6x5"
    assert "# wall" in text
    assert "#D..C#" in text
    assert text.endswith("A chest sits across from the stairs, and the water is only a puddle.\n")

    tiled = to_tiled(level, tile_size=8, image_name="mill-cellar.tileset.png")
    assert tiled["type"] == "map"
    assert tiled["version"] == "1.10"
    assert tiled["orientation"] == "orthogonal"
    assert (tiled["width"], tiled["height"]) == (6, 5)
    assert (tiled["tilewidth"], tiled["tileheight"]) == (8, 8)
    layer = tiled["layers"][0]
    assert len(layer["data"]) == 30
    assert layer["data"][:6] == [1, 1, 1, 1, 1, 1]
    # D is the third glyph, so its gid is 3. Floor is gid 2.
    assert layer["data"][6:12] == [1, 3, 2, 2, 4, 1]
    tileset = tiled["tilesets"][0]
    assert tileset["firstgid"] == 1
    assert tileset["image"] == "mill-cellar.tileset.png"
    assert tileset["tilecount"] == len(GLYPHS)
    assert tileset["tiles"][0]["properties"][0]["value"] == "#"
    assert tiled["properties"][1]["value"] == "grok-asset-helper"


def test_write_level_png_matches_the_legend(tmp_path: Path) -> None:
    level = validate(_cellar(), width=6, height=5)
    paths = write_level(level, tmp_path / "mill-cellar", tile_size=8)
    written = {path.name: path for path in paths}
    document = json.loads(written["mill-cellar.json"].read_text(encoding="utf-8"))
    assert document["kind"] == "level"
    assert document["legend"]["~"] == "water"
    tmj = json.loads(written["mill-cellar.tmj"].read_text(encoding="utf-8"))
    assert tmj["tilesets"][0]["image"] == "mill-cellar.tileset.png"

    width, height, pixels = _read_rgba(written["mill-cellar.tileset.png"])
    assert (width, height) == (8 * len(GLYPHS), 8)
    wall = TILE_COLORS["#"]
    floor = TILE_COLORS["."]
    assert pixels[0:4] == bytes(wall)
    assert pixels[8 * 4 : 8 * 4 + 4] == bytes(floor)


def test_schema_locks_the_requested_size() -> None:
    name, schema = schema_for(6, 5)
    assert name == "level_layout"
    assert schema["properties"]["width"]["const"] == 6
    assert schema["properties"]["height"]["const"] == 5
    assert schema["properties"]["rows"]["items"]["pattern"] == "^[#.DCS~*]{6}$"
    assert schema["additionalProperties"] is False


def test_rejects_bad_glyphs_size_and_two_markers() -> None:
    broken = _cellar()
    broken["rows"][1] = "#D..X#"
    with pytest.raises(OutputError, match="Row 2"):
        validate(broken, width=6, height=5)
    broken = _cellar()
    broken["rows"][2] = "#.*..#"
    with pytest.raises(OutputError, match="one \\* marker"):
        validate(broken, width=6, height=5)
    broken = _cellar()
    broken["width"] = True
    with pytest.raises(OutputError, match="6 by 5"):
        validate(broken, width=6, height=5)
    with pytest.raises(UserError, match="width"):
        check_dimensions(3, 5, 16)
    with pytest.raises(UserError, match="tile size"):
        check_dimensions(6, 5, 4)


def test_generate_uses_the_callers_name() -> None:
    class _Client:
        def complete_json(self, **kwargs: object) -> object:
            from grok_asset_helper.client import Completion

            assert kwargs["schema_name"] == "level_layout"
            assert "6 cells wide and 5 cells tall" in kwargs["user"]
            return Completion(
                data=_cellar(),
                model="grok-4.7",
                input_tokens=9,
                output_tokens=40,
            )

    level, completion = generate(
        _Client(),  # type: ignore[arg-type]
        "a mill cellar",
        width=6,
        height=5,
        model="grok-4.7",
        effort="low",
        max_output_tokens=8192,
        name="Wheel Pit",
    )
    assert level.name == "Wheel Pit"
    assert level.rows[1] == "#D..C#"
    assert completion.input_tokens == 9


def test_cli_writes_four_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XAI_API_KEY", "test-key-not-real")

    class _Client:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            return None

        def complete_json(self, **kwargs: object) -> object:
            from grok_asset_helper.client import Completion

            schema = kwargs["schema"]
            width = schema["properties"]["width"]["const"]
            height = schema["properties"]["height"]["const"]
            rows = ["#" * width for _ in range(height)]
            middle = list(rows[1])
            middle[1] = "D"
            middle[2] = "*"
            rows[1] = "".join(middle)
            return Completion(
                data={
                    "name": "Closet",
                    "width": width,
                    "height": height,
                    "rows": rows,
                    "notes": "Barely a room.",
                },
                model="grok-4.7",
                input_tokens=5,
                output_tokens=6,
            )

    monkeypatch.setattr("grok_asset_helper.cli.XAIClient", _Client)
    destination = tmp_path / "out" / "closet"
    code = main(
        [
            "level",
            "a closet",
            "--width",
            "4",
            "--height",
            "4",
            "--tile-size",
            "8",
            "-o",
            str(destination),
        ]
    )
    captured = capsys.readouterr()
    assert code == 0
    assert (tmp_path / "out" / "closet.json").is_file()
    assert (tmp_path / "out" / "closet.txt").is_file()
    assert (tmp_path / "out" / "closet.tmj").is_file()
    assert (tmp_path / "out" / "closet.tileset.png").is_file()
    assert "test-key-not-real" not in (tmp_path / "out" / "closet.json").read_text(encoding="utf-8")
    assert "5 input tokens" in captured.err
    grid = (tmp_path / "out" / "closet.txt").read_text(encoding="utf-8")
    assert "#D*#" in grid


def test_cli_checks_size_before_asking_for_a_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    code = main(["level", "a closet", "--width", "2", "--height", "4"])
    captured = capsys.readouterr()
    assert code == 2
    assert "width" in captured.err
