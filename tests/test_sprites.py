"""Sprite generation requests and the pixel / Game Boy Color post-process."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from grok_asset_helper.cli import main
from grok_asset_helper.client import XAIClient
from grok_asset_helper.errors import OutputError, UserError
from grok_asset_helper.pixel import (
    PALETTES,
    apply_palette,
    is_exact_rgb555,
    knock_out_background,
    quantize_gbc,
    reduce_colors,
    resize_nearest,
    snap_rgb555,
)
from grok_asset_helper.sprites import build_prompt, render_sprite

SECRET = "test-key-not-real"


def _png(size: tuple[int, int], paint) -> bytes:
    image = Image.new("RGBA", size, (255, 0, 255, 255))
    paint(image)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _solid_center(image: Image.Image) -> None:
    pixels = image.load()
    width, height = image.size
    for y in range(height // 4, height - height // 4):
        for x in range(width // 4, width - width // 4):
            pixels[x, y] = (20, 180, 40, 255)


class _Transport:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls: list[dict] = []

    def send(self, method: str, url: str, headers: dict[str, str], body: bytes | None) -> object:
        self.calls.append({"method": method, "url": url, "headers": headers, "body": body})
        raw = json.dumps(self.payload).encode("utf-8")

        class _Response:
            status = 200
            body = raw

        return _Response()


def test_generate_image_requests_base64_and_reports_cost() -> None:
    raw = _png((4, 4), _solid_center)
    transport = _Transport(
        {
            "model": "grok-imagine-image-2.0",
            "data": [{"b64_json": base64.b64encode(raw).decode("ascii"), "url": None}],
            "usage": {"cost_in_usd_ticks": 400_000_000},
        }
    )
    client = XAIClient(api_key=SECRET, transport=transport)
    result = client.generate_image(prompt="a gold coin", quality="low", resolution="1k")

    assert result.data == raw
    assert result.cost_usd == pytest.approx(0.04)
    assert result.usage_line() == "grok-imagine-image-2.0: reported cost $0.0400"
    call = transport.calls[0]
    assert call["url"] == "https://api.x.ai/v1/images/generations"
    assert call["headers"]["Authorization"] == f"Bearer {SECRET}"
    body = json.loads(call["body"])
    assert SECRET not in call["body"].decode("utf-8")
    assert body == {
        "model": "grok-imagine-image-2.0",
        "prompt": "a gold coin",
        "n": 1,
        "aspect_ratio": "1:1",
        "resolution": "1k",
        "quality": "low",
        "response_format": "b64_json",
    }


def test_missing_base64_is_an_output_error() -> None:
    transport = _Transport({"data": [{"url": "https://example.invalid/temp.jpg", "b64_json": None}]})
    client = XAIClient(api_key=SECRET, transport=transport)
    with pytest.raises(OutputError, match="base64"):
        client.generate_image(prompt="a coin")


def test_prompt_asks_for_a_magenta_field() -> None:
    prompt = build_prompt("  a small gold coin  ")
    assert "a small gold coin" in prompt
    assert "#FF00FF" in prompt
    with pytest.raises(UserError, match="empty"):
        build_prompt("   ")


def test_magenta_backdrop_is_removed_and_a_busy_border_is_kept() -> None:
    image = Image.new("RGBA", (8, 8), (255, 0, 255, 255))
    image.putpixel((3, 3), (20, 180, 40, 255))
    image.putpixel((4, 4), (20, 180, 40, 100))
    cleared = knock_out_background(image)
    assert cleared.getpixel((0, 0))[3] == 0
    assert cleared.getpixel((3, 3))[:3] == (20, 180, 40)
    assert cleared.getpixel((4, 4))[3] == 0

    busy = Image.new("RGBA", (6, 6), (10, 20, 30, 255))
    busy.putpixel((0, 0), (200, 10, 10, 255))
    busy.putpixel((0, 1), (255, 0, 255, 255))
    busy.putpixel((1, 1), (255, 0, 255, 255))
    kept = knock_out_background(busy)
    assert kept.getpixel((5, 5))[3] == 255
    assert kept.getpixel((0, 0))[3] == 255
    assert kept.getpixel((0, 1))[3] == 0
    assert kept.getpixel((1, 1))[3] == 0


def test_nearest_resize_and_named_palette() -> None:
    image = Image.new("RGBA", (2, 2), (255, 0, 0, 255))
    image.putpixel((0, 0), (0, 0, 0, 0))
    scaled = resize_nearest(image, 4)
    assert scaled.size == (4, 4)
    assert scaled.getpixel((0, 0))[3] == 0
    assert scaled.getpixel((3, 3))[:3] == (255, 0, 0)

    snapped = apply_palette(image, PALETTES["gameboy"])
    opaque = {
        snapped.getpixel((x, y))[:3]
        for y in range(snapped.height)
        for x in range(snapped.width)
        if snapped.getpixel((x, y))[3] == 255
    }
    assert opaque <= set(PALETTES["gameboy"])
    assert snapped.getpixel((0, 0))[3] == 0


def test_gbc_quantize_is_8x8_and_three_exact_colors() -> None:
    image = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    for x in range(6):
        image.putpixel((x, 0), (255, 0, 0, 255))
        image.putpixel((x, 1), (0, 255, 0, 255))
        image.putpixel((x, 2), (0, 0, 255, 255))
    image.putpixel((0, 3), (255, 255, 0, 255))
    image.putpixel((1, 3), (255, 255, 0, 127))
    result = quantize_gbc(image)

    opaque: set[tuple[int, int, int]] = set()
    for y in range(0, 16, 8):
        for x in range(0, 16, 8):
            tile: set[tuple[int, int, int]] = set()
            for py in range(y, y + 8):
                for px in range(x, x + 8):
                    red, green, blue, alpha = result.getpixel((px, py))
                    assert alpha in (0, 255)
                    if alpha == 255:
                        assert is_exact_rgb555(red, green, blue)
                        tile.add((red, green, blue))
            assert len(tile) <= 3
            opaque |= tile
    assert result.size == (16, 16)
    assert result.getpixel((0, 0))[3] == 0
    # 10x10 content is centered in 16x16, so source (0, 0) lands at (3, 3).
    assert result.getpixel((3, 3))[:3] == (255, 0, 0)
    assert len(opaque) == 3
    assert (255, 255, 0) not in opaque
    assert (255, 0, 0) in opaque
    assert snap_rgb555(255, 0, 0) == (255, 0, 0)
    assert reduce_colors([(255, 0, 0), (0, 255, 0)], 3) == ((255, 0, 0), (0, 255, 0))


def test_render_sprite_pipeline_uses_the_image_api() -> None:
    raw = _png((8, 8), _solid_center)

    class _Client:
        def __init__(self) -> None:
            self.prompt = ""

        def generate_image(self, **kwargs: object) -> object:
            from grok_asset_helper.client import ImageResult

            self.prompt = kwargs["prompt"]
            assert kwargs["quality"] == "low"
            assert kwargs["model"] == "grok-imagine-image-2.0"
            return ImageResult(data=raw, model="grok-imagine-image-2.0", cost_usd=None)

    client = _Client()
    image, result = render_sprite(client, "a sprout", size=16, gbc=True)  # type: ignore[arg-type]
    assert result.usage_line().endswith("image ready")
    assert "a sprout" in client.prompt
    assert image.size == (16, 16)
    assert image.getpixel((0, 0))[3] == 0


def test_cli_writes_a_gbc_png(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XAI_API_KEY", SECRET)
    raw = _png((12, 12), _solid_center)

    class _Client:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            return None

        def generate_image(self, **_kwargs: object) -> object:
            from grok_asset_helper.client import ImageResult

            return ImageResult(data=raw, model="grok-imagine-image-2.0", cost_usd=0.04)

    monkeypatch.setattr("grok_asset_helper.cli.XAIClient", _Client)
    destination = tmp_path / "coin"
    code = main(["sprite", "a gold coin", "--gbc", "--size", "16", "-o", str(destination)])
    captured = capsys.readouterr()
    assert code == 0
    path = tmp_path / "coin.png"
    assert path.is_file()
    assert f"wrote {path}" in captured.out
    assert "$0.0400" in captured.err
    assert SECRET not in path.read_bytes().decode("latin-1")
    with Image.open(path) as image:
        sprite = image.convert("RGBA")
        assert sprite.size == (16, 16)
        colors = {
            sprite.getpixel((x, y))[:3]
            for y in range(sprite.height)
            for x in range(sprite.width)
            if sprite.getpixel((x, y))[3] == 255
        }
    assert len(colors) <= 3
    assert all(is_exact_rgb555(*color) for color in colors)


def test_cli_rejects_a_gbc_size_before_the_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    code = main(["sprite", "a coin", "--gbc", "--size", "12"])
    captured = capsys.readouterr()
    assert code == 2
    assert "multiple of 8" in captured.err


def test_gbc_and_palette_together_are_rejected() -> None:
    from grok_asset_helper.sprites import check_options

    with pytest.raises(UserError, match="not both"):
        check_options(16, "pico-8", True)
