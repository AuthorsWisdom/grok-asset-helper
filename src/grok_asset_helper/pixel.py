"""Turn a generated picture into a small sprite.

Game Boy Color mode follows the object rules gbc-tile-packer checks: 8x8
cells, alpha below 128 treated as transparent, and at most three opaque
colors. Those colors are the 8-bit expansion of 5-bit channels, where 0
stays 0 and 31 becomes 255, so a later hardware check does not have to
round them.
"""

from __future__ import annotations

import io
from collections.abc import Sequence

from PIL import Image

from grok_asset_helper.errors import OutputError

# Published PICO-8 palette, and the four greens commonly used for DMG mockups.
PALETTES: dict[str, tuple[tuple[int, int, int], ...]] = {
    "pico-8": (
        (0, 0, 0),
        (29, 43, 83),
        (126, 37, 83),
        (0, 135, 81),
        (171, 82, 54),
        (95, 87, 79),
        (194, 195, 199),
        (255, 241, 232),
        (255, 0, 77),
        (255, 163, 0),
        (255, 236, 39),
        (0, 228, 54),
        (41, 173, 255),
        (131, 118, 156),
        (255, 119, 168),
        (255, 204, 170),
    ),
    "gameboy": (
        (15, 56, 15),
        (48, 98, 48),
        (139, 172, 15),
        (155, 188, 15),
    ),
}

_MAGENTA = (255, 0, 255)
_GBC_OPAQUE = 3
_TILE = 8


def load_rgba(data: bytes) -> Image.Image:
    try:
        with Image.open(io.BytesIO(data)) as image:
            rgba = image.convert("RGBA")
            rgba.load()
            return rgba
    except OutputError:
        raise
    except Exception as exc:
        raise OutputError(f"The image data could not be read ({exc}).") from exc


def knock_out_background(image: Image.Image, tolerance: int = 32) -> Image.Image:
    """Clear a flat backdrop that touches the border, and border-connected magenta.

    The sprite prompt asks for a magenta field. Generations are not perfectly
    flat, so a border whose colors sit near one median is flooded inward.
    A busy border is left alone except for magenta, so a full-frame picture
    is not eaten.
    """

    sprite = image.convert("RGBA")
    width, height = sprite.size
    pixels = sprite.load()
    edge: list[tuple[int, int, int]] = []
    for x in range(width):
        edge.append(pixels[x, 0][:3])
        edge.append(pixels[x, height - 1][:3])
    for y in range(height):
        edge.append(pixels[0, y][:3])
        edge.append(pixels[width - 1, y][:3])
    median = tuple(sorted(color[channel] for color in edge)[len(edge) // 2] for channel in range(3))
    flat = all(_near(color, median, tolerance) for color in edge)

    def clears(rgb: tuple[int, int, int]) -> bool:
        if _near(rgb, _MAGENTA, tolerance):
            return True
        return flat and _near(rgb, median, tolerance)

    visited: set[tuple[int, int]] = set()
    stack: list[tuple[int, int]] = []
    for x in range(width):
        stack.append((x, 0))
        stack.append((x, height - 1))
    for y in range(height):
        stack.append((0, y))
        stack.append((width - 1, y))
    while stack:
        x, y = stack.pop()
        if x < 0 or y < 0 or x >= width or y >= height or (x, y) in visited:
            continue
        visited.add((x, y))
        red, green, blue, alpha = pixels[x, y]
        if alpha < 128 or clears((red, green, blue)):
            pixels[x, y] = (0, 0, 0, 0)
            stack.extend(((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))
    return sprite


def resize_nearest(image: Image.Image, size: int) -> Image.Image:
    if image.size == (size, size):
        return image.convert("RGBA")
    return image.convert("RGBA").resize((size, size), Image.Resampling.NEAREST)


def apply_palette(
    image: Image.Image,
    colors: Sequence[tuple[int, int, int]],
) -> Image.Image:
    """Map opaque pixels to the nearest palette color. Alpha below 128 is clear."""

    if not colors:
        raise OutputError("A palette needs at least one color.")
    source = image.convert("RGBA")
    painted = []
    for red, green, blue, alpha in _rgba_pixels(source):
        if alpha < 128:
            painted.append((0, 0, 0, 0))
            continue
        nearest = min(colors, key=lambda color: (_distance(color, (red, green, blue)), color))
        painted.append((*nearest, 255))
    result = Image.new("RGBA", source.size)
    result.putdata(painted)
    return result


def quantize_gbc(image: Image.Image, opaque_colors: int = _GBC_OPAQUE) -> Image.Image:
    """Fit a sprite to Game Boy Color object limits.

    The canvas is padded to a multiple of 8. The whole sprite shares one
    set of at most three opaque colors, so every 8x8 cell stays inside the
    per-tile limit as well. Index 0 is transparency, which makes four
    indexes in the hardware palette.
    """

    if opaque_colors < 1:
        raise OutputError("A Game Boy Color sprite needs at least one opaque color.")
    padded = _pad_to_tiles(image.convert("RGBA"))
    samples = [
        snap_rgb555(red, green, blue)
        for red, green, blue, alpha in _rgba_pixels(padded)
        if alpha >= 128
    ]
    if not samples:
        return Image.new("RGBA", padded.size, (0, 0, 0, 0))
    palette = reduce_colors(samples, opaque_colors)
    painted = []
    for red, green, blue, alpha in _rgba_pixels(padded):
        if alpha < 128:
            painted.append((0, 0, 0, 0))
            continue
        snapped = snap_rgb555(red, green, blue)
        nearest = min(palette, key=lambda color: (_distance(color, snapped), color))
        painted.append((*nearest, 255))
    result = Image.new("RGBA", padded.size)
    result.putdata(painted)
    return result


def flatten_alpha(image: Image.Image) -> Image.Image:
    source = image.convert("RGBA")
    painted = [
        (0, 0, 0, 0) if alpha < 128 else (red, green, blue, 255)
        for red, green, blue, alpha in _rgba_pixels(source)
    ]
    result = Image.new("RGBA", source.size)
    result.putdata(painted)
    return result


def snap_rgb555(red: int, green: int, blue: int) -> tuple[int, int, int]:
    return (_expand_channel(red >> 3), _expand_channel(green >> 3), _expand_channel(blue >> 3))


def is_exact_rgb555(red: int, green: int, blue: int) -> bool:
    return snap_rgb555(red, green, blue) == (red, green, blue)


def reduce_colors(
    samples: Sequence[tuple[int, int, int]],
    limit: int,
) -> tuple[tuple[int, int, int], ...]:
    """Merge the least common colors into their nearest neighbor until limit remain."""

    counts: dict[tuple[int, int, int], int] = {}
    for color in samples:
        counts[color] = counts.get(color, 0) + 1
    while len(counts) > limit:
        victim = min(counts, key=lambda color: (counts[color], color))
        others = [color for color in counts if color != victim]
        host = min(others, key=lambda color: (_distance(color, victim), color))
        counts[host] = counts[host] + counts.pop(victim)
    return tuple(sorted(counts, key=lambda color: (color[0] * 299 + color[1] * 587 + color[2] * 114, color)))


def _rgba_pixels(image: Image.Image) -> list[tuple[int, int, int, int]]:
    """Pixel tuples. Pillow 13 deprecates getdata in favor of get_flattened_data."""

    reader = getattr(image, "get_flattened_data", None)
    if reader is None:
        reader = image.getdata
    return [pixel for pixel in reader()]


def _expand_channel(five: int) -> int:
    five = max(0, min(31, five))
    return (five << 3) | (five >> 2)


def _pad_to_tiles(image: Image.Image, tile: int = _TILE) -> Image.Image:
    width, height = image.size
    new_width = max(tile, ((width + tile - 1) // tile) * tile)
    new_height = max(tile, ((height + tile - 1) // tile) * tile)
    if (new_width, new_height) == (width, height):
        return image
    canvas = Image.new("RGBA", (new_width, new_height), (0, 0, 0, 0))
    canvas.paste(image, ((new_width - width) // 2, (new_height - height) // 2))
    return canvas


def _near(color: tuple[int, int, int], other: tuple[int, int, int], tolerance: int) -> bool:
    return max(abs(color[channel] - other[channel]) for channel in range(3)) <= tolerance


def _distance(left: tuple[int, int, int], right: tuple[int, int, int]) -> int:
    return sum((left[channel] - right[channel]) ** 2 for channel in range(3))
