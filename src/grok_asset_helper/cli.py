"""Command line for grok-asset-helper."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from grok_asset_helper import __version__
from grok_asset_helper.client import DEFAULT_BASE_URL, DEFAULT_TEXT_MODEL, XAIClient
from grok_asset_helper.dialogue import generate, render
from grok_asset_helper.errors import GrokAssetError, UserError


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
        description="Generate placeholder game text with the xAI Grok API.",
        epilog=(
            "Christopher Espinoza, Seven Swords Productions. "
            "The API key is read from XAI_API_KEY."
        ),
    )
    parser.add_argument("--version", action="version", version=f"grok-asset-helper {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    _register_dialogue(commands)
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
    command.add_argument("--model", default=DEFAULT_TEXT_MODEL, help=f"Text model (default {DEFAULT_TEXT_MODEL}).")
    command.add_argument(
        "--effort",
        choices=("low", "medium", "high", "xhigh"),
        default="low",
        help="Reasoning effort. low is the default because placeholder text does not need a long think.",
    )
    command.add_argument(
        "--max-output-tokens",
        type=int,
        default=4096,
        help="Cap on output tokens, including reasoning tokens (default 4096).",
    )
    command.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Write the text to this file. Without it, the text goes to stdout.",
    )
    command.add_argument("--timeout", type=float, default=180, help="HTTP timeout in seconds.")
    command.add_argument(
        "--api-base",
        default=DEFAULT_BASE_URL,
        help=f"API root (default {DEFAULT_BASE_URL}).",
    )
    command.set_defaults(func=_run_dialogue)


def _run_dialogue(args: argparse.Namespace) -> int:
    if args.max_output_tokens < 1:
        raise UserError("--max-output-tokens must be at least 1.")
    document, completion = generate(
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


def _emit(text: str, path: Path | None) -> None:
    if path is None:
        sys.stdout.write(text)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"wrote {path}")
