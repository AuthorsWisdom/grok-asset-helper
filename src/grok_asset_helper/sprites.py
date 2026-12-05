"""Placeholder sprites from the xAI image API, then pixel post-processing.

Image generation is POST /v1/images/generations with grok-imagine-image-2.0.
See https://docs.x.ai/developers/model-capabilities/images/generation
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from grok_asset_helper.client import DEFAULT_IMAGE_MODEL, ImageResult, XAIClient
from grok_asset_helper.errors import UserError
from grok_asset_helper.pixel import (
    PALETTES,
    apply_palette,
    flatten_alpha,
    knock_out_background,
    load_rgba,
    quantize_gbc,
    resize_nearest,
)

MIN_SIZE = 8
MAX_SIZE = 256
DEFAULT_SIZE = 32

_PROMPT = (
    "A single game sprite of the subject, centered, fully visible, flat even lighting, "
    "no text, no border, no scenery, no drop shadow, isolated on a solid chroma-key "
    "magenta background (#FF00FF). Subject: {subject}"
)


def check_options(size: int, palette: str, gbc: bool) -> None:
    if type(size) is not int or not MIN_SIZE <= size <= MAX_SIZE:
        raise UserError(f"size must be an integer from {MIN_SIZE} to {MAX_SIZE}.")
    if palette != "keep" and palette not in PALETTES:
        raise UserError(f"palette must be keep, {', '.join(PALETTES)}.")
    if gbc and palette != "keep":
        raise UserError("Use either --gbc or --palette, not both.")
    if gbc and size % 8 != 0:
        raise UserError("--gbc needs a size that is a multiple of 8.")


def build_prompt(subject: str) -> str:
    text = " ".join(subject.split())
    if not text:
        raise UserError("Give a short prompt. An empty prompt has nothing to draw.")
    return _PROMPT.format(subject=text)


def render_sprite(
    client: XAIClient,
    subject: str,
    *,
    model: str = DEFAULT_IMAGE_MODEL,
    size: int = DEFAULT_SIZE,
    palette: str = "keep",
    gbc: bool = False,
    keep_background: bool = False,
    quality: str = "low",
    resolution: str = "1k",
) -> tuple[Image.Image, ImageResult]:
    check_options(size, palette, gbc)
    result = client.generate_image(
        prompt=build_prompt(subject),
        model=model,
        quality=quality,
        resolution=resolution,
    )
    image = load_rgba(result.data)
    if not keep_background:
        image = knock_out_background(image)
    image = resize_nearest(image, size)
    if gbc:
        image = quantize_gbc(image)
    elif palette != "keep":
        image = apply_palette(image, PALETTES[palette])
    else:
        image = flatten_alpha(image)
    return image, result


def save_png(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG")
