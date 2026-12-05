"""Command line for grok-asset-helper."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from grok_asset_helper import __version__
from grok_asset_helper.client import (
    DEFAULT_BASE_URL,
    DEFAULT_IMAGE_MODEL,
    DEFAULT_TEXT_MODEL,
    IMAGE_QUALITIES,
    IMAGE_RESOLUTIONS,
    XAIClient,
)
from grok_asset_helper.dialogue import generate as generate_dialogue
from grok_asset_helper.dialogue import render
from grok_asset_helper.errors import GrokAssetError, UserError
from grok_asset_helper.levels import (
    DEFAULT_HEIGHT,
    DEFAULT_TILE_SIZE,
    DEFAULT_WIDTH,
    check_dimensions,
    generate as generate_level,
    slug,
    write_level,
)
from grok_asset_helper.pixel import PALETTES
from grok_asset_helper.sprites import (
    DEFAULT_SIZE,
    check_options,
    render_sprite,
    save_png,
)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except GrokAssetError as exc:
        print(f"grok-asset-helper: {exc}", file=sys.stderr)
        return exc.exit_code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="grok-asset-helper",
        description=(
            "Generate placeholder game text, level layouts, and sprites with the xAI Grok API."
        ),
        epilog=(
            "Christopher Espinoza, Seven Swords Productions. "
            "The API key is read from XAI_API_KEY."
        ),
    )
    parser.add_argument("--version", action="version", version=f"grok-asset-helper {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    _register_dialogue(commands)
    _register_level(commands)
    _register_sprite(commands)
    return parser


def client_from_args(args: argparse.Namespace) -> XAIClient:
    return XAIClient(base_url=args.api_base, timeout=args.timeout)


def _register_dialogue(commands: argparse._SubParsersAction) -> None:
    command = commands.add_parser(
        "dialogue",
        help="Write NPC dialogue, an item description, or quest text.",
        description=(
            "Write NPC dialogue, an item description, or quest text from a short prompt. "
            "The model returns JSON. --format ink or --format yarn renders that JSON locally."
        ),
    )
    command.add_argument("prompt", help="What the text is about, in a sentence or two.")
    command.add_argument(
        "--kind",
        choices=("dialogue", "item", "quest"),
        default="dialogue",
        help="dialogue tree (default), item description, or quest.",
    )
    command.add_argument(
        "--format",
        choices=("json", "ink", "yarn"),
        default="json",
        help="json (default), Ink, or Yarn Spinner.",
    )
    command.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Write the text to this file. Without it, the text goes to stdout.",
    )
    _add_model_flags(command, max_output_tokens=4096)
    command.set_defaults(func=_run_dialogue)


def _run_dialogue(args: argparse.Namespace) -> int:
    if args.max_output_tokens < 1:
        raise UserError("--max-output-tokens must be at least 1.")
    document, completion = generate_dialogue(
        client_from_args(args),
        args.kind,
        args.prompt,
        model=args.model,
        effort=args.effort,
        max_output_tokens=args.max_output_tokens,
    )
    _emit(render(document, args.format), args.output)
    print(completion.usage_line(), file=sys.stderr)
    return 0


def _register_level(commands: argparse._SubParsersAction) -> None:
    command = commands.add_parser(
        "level",
        help="Design a room as JSON, an ASCII grid, and a Tiled map.",
        description=(
            "Design a top-down room. Writes a JSON layout, an ASCII grid, a Tiled "
            ".tmj map, and a small legend PNG the map can draw."
        ),
    )
    command.add_argument("prompt", help="What the room is, in a sentence or two.")
    command.add_argument("--width", type=int, default=DEFAULT_WIDTH, help=f"Cells across (default {DEFAULT_WIDTH}).")
    command.add_argument("--height", type=int, default=DEFAULT_HEIGHT, help=f"Cells down (default {DEFAULT_HEIGHT}).")
    command.add_argument(
        "--tile-size",
        type=int,
        default=DEFAULT_TILE_SIZE,
        help=f"Tiled tile size in pixels (default {DEFAULT_TILE_SIZE}). Use 8 for Game Boy tiles.",
    )
    command.add_argument("--name", default="", help="Room name. The model's name is used when this is omitted.")
    command.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Path stem. Writes .json, .txt, .tmj, and .tileset.png. Defaults to a slug of the room name.",
    )
    _add_model_flags(command, max_output_tokens=8192)
    command.set_defaults(func=_run_level)


def _run_level(args: argparse.Namespace) -> int:
    if args.max_output_tokens < 1:
        raise UserError("--max-output-tokens must be at least 1.")
    check_dimensions(args.width, args.height, args.tile_size)
    level, completion = generate_level(
        client_from_args(args),
        args.prompt,
        width=args.width,
        height=args.height,
        model=args.model,
        effort=args.effort,
        max_output_tokens=args.max_output_tokens,
        name=args.name,
    )
    stem = args.output if args.output is not None else Path(slug(level.name))
    if stem.suffix.lower() in {".json", ".txt", ".tmj", ".png"}:
        stem = stem.with_suffix("")
    for path in write_level(level, stem, args.tile_size):
        print(f"wrote {path}")
    print(completion.usage_line(), file=sys.stderr)
    return 0


def _register_sprite(commands: argparse._SubParsersAction) -> None:
    command = commands.add_parser(
        "sprite",
        help="Generate a placeholder sprite and turn it into pixel art.",
        description=(
            "Generate a placeholder sprite with the xAI image API, then scale it "
            "to pixel art. --gbc quantizes it for a Game Boy Color object: 8x8 "
            "alignment and four indexes (transparent plus three opaque RGB555 colors), "
            "which gbc-tile-packer can check."
        ),
    )
    command.add_argument("prompt", help="What the sprite is, in a sentence or two.")
    command.add_argument("--size", type=int, default=DEFAULT_SIZE, help=f"Square pixel size (default {DEFAULT_SIZE}).")
    command.add_argument(
        "--palette",
        choices=("keep", *PALETTES),
        default="keep",
        help="keep the scaled colors, or snap to pico-8 or gameboy.",
    )
    command.add_argument(
        "--gbc",
        action="store_true",
        help="Quantize to a 4-color Game Boy Color sprite (transparent plus 3 colors) on an 8x8 grid.",
    )
    command.add_argument(
        "--keep-background",
        action="store_true",
        help="Leave the generated backdrop in the picture.",
    )
    command.add_argument(
        "--quality",
        choices=IMAGE_QUALITIES,
        default="low",
        help="Image quality. low is the default so a placeholder stays on the cheap rate.",
    )
    command.add_argument(
        "--resolution",
        choices=IMAGE_RESOLUTIONS,
        default="1k",
        help="Image resolution before downscaling (default 1k).",
    )
    command.add_argument(
        "--model",
        default=DEFAULT_IMAGE_MODEL,
        help=f"Image model (default {DEFAULT_IMAGE_MODEL}).",
    )
    command.add_argument(
        "-o",
        "--output",
        type=Path,
        help="PNG path (default sprite.png).",
    )
    command.add_argument("--timeout", type=float, default=180, help="HTTP timeout in seconds.")
    command.add_argument(
        "--api-base",
        default=DEFAULT_BASE_URL,
        help=f"API root (default {DEFAULT_BASE_URL}).",
    )
    command.set_defaults(func=_run_sprite)


def _run_sprite(args: argparse.Namespace) -> int:
    check_options(args.size, args.palette, args.gbc)
    image, result = render_sprite(
        client_from_args(args),
        args.prompt,
        model=args.model,
        size=args.size,
        palette=args.palette,
        gbc=args.gbc,
        keep_background=args.keep_background,
        quality=args.quality,
        resolution=args.resolution,
    )
    path = args.output if args.output is not None else Path("sprite.png")
    if path.suffix.lower() != ".png":
        path = path.with_suffix(".png")
    save_png(image, path)
    print(f"wrote {path}")
    print(result.usage_line(), file=sys.stderr)
    return 0


def _add_model_flags(command: argparse.ArgumentParser, *, max_output_tokens: int) -> None:
    command.add_argument("--model", default=DEFAULT_TEXT_MODEL, help=f"Text model (default {DEFAULT_TEXT_MODEL}).")
    command.add_argument(
        "--effort",
        choices=("low", "medium", "high", "xhigh"),
        default="low",
        help="Reasoning effort. low is the default because a placeholder does not need a long think.",
    )
    command.add_argument(
        "--max-output-tokens",
        type=int,
        default=max_output_tokens,
        help=f"Cap on output tokens, including reasoning tokens (default {max_output_tokens}).",
    )
    command.add_argument("--timeout", type=float, default=180, help="HTTP timeout in seconds.")
    command.add_argument(
        "--api-base",
        default=DEFAULT_BASE_URL,
        help=f"API root (default {DEFAULT_BASE_URL}).",
    )


def _emit(text: str, path: Path | None) -> None:
    if path is None:
        sys.stdout.write(text)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"wrote {path}")
