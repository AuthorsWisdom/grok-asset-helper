"""Write a small uncompressed RGBA PNG.

The level command uses this for the Tiled legend strip. Sprite work uses
Pillow instead, because those images are scaled and quantized.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def write_rgba(path: Path, width: int, height: int, pixels: bytes) -> None:
    """Write an 8-bit RGBA PNG. pixels is row-major, 4 bytes per pixel."""

    if width < 1 or height < 1:
        raise ValueError("PNG dimensions must be positive.")
    if len(pixels) != width * height * 4:
        raise ValueError("RGBA buffer has the wrong length.")
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        start = y * stride
        raw.extend(pixels[start : start + stride])
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    blob = b"".join(
        (
            _chunk(b"IHDR", header),
            _chunk(b"IDAT", zlib.compress(bytes(raw), 9)),
            _chunk(b"IEND", b""),
        )
    )
    path.write_bytes(_SIGNATURE + blob)


def _chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)
