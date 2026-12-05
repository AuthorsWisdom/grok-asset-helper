"""Dialogue, item, and quest validation and the Ink and Yarn renderers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from grok_asset_helper.cli import main
from grok_asset_helper.dialogue import (
    generate,
    render,
    schema_for,
    user_prompt,
    validate,
)
from grok_asset_helper.errors import OutputError, UserError

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


WELL_INK = """\
// The Dry Well
// speaker: Mara

=== start ===
The well's been dry since the thaw. I hear water under the mill, but I won't go down there.
* [Offer to look under the mill] -> mill
* [Leave her to the buckets] -> END

=== mill ===
There's a grate in the wheel pit. If you bring me a coin from the dark, I'll know you went.
-> END
"""

WELL_YARN = """\
title: start
---
The well's been dry since the thaw. I hear water under the mill, but I won't go down there.
-> Offer to look under the mill
    <<jump mill>>
-> Leave her to the buckets
    <<stop>>
===

title: mill
---
There's a grate in the wheel pit. If you bring me a coin from the dark, I'll know you went.
<<stop>>
===
"""

ITEM_INK = """\
// item: Rusty Key
=== rusty_key ===
A small iron key, pitted with rust.
It still turns, if you lean on it.
The mill door, if the lock isn't new.
-> END
"""

QUEST_INK = """\
// The Dry Well
// giver: Mara
// The water under the village is gone.

=== find_the_grate ===
Find the grate in the old mill.
Mara hears water under the mill.
-> bring_the_coin

=== bring_the_coin ===
Bring Mara a coin from the dark.
A coin from below the grate will do as proof.
Reward: a spare lantern
-> END
"""

QUEST_YARN = """\
title: find_the_grate
---
The Dry Well
The water under the village is gone.
Find the grate in the old mill.
Mara hears water under the mill.
<<jump bring_the_coin>>
===

title: bring_the_coin
---
Bring Mara a coin from the dark.
A coin from below the grate will do as proof.
Reward: a spare lantern
<<stop>>
===
"""


def test_dialogue_fixture_renders_json_ink_and_yarn() -> None:
    tree = validate("dialogue", _load("well.json"))
    rendered = json.loads(render(tree, "json"))
    assert rendered["kind"] == "dialogue"
    assert rendered["speaker"] == "Mara"
    assert rendered["nodes"][0]["id"] == "start"
    assert render(tree, "ink") == WELL_INK
    assert render(tree, "yarn") == WELL_YARN


def test_item_and_quest_fixtures() -> None:
    item = validate("item", _load("item.json"))
    quest = validate("quest", _load("quest.json"))
    assert json.loads(render(item, "json"))["name"] == "Rusty Key"
    assert render(item, "ink") == ITEM_INK
    assert "title: rusty_key" in render(item, "yarn")
    assert render(quest, "ink") == QUEST_INK
    assert render(quest, "yarn") == QUEST_YARN


def test_done_is_normalized_to_end_and_brackets_are_stripped() -> None:
    tree = validate(
        "dialogue",
        {
            "title": "Gate",
            "speaker": "Guard",
            "nodes": [
                {
                    "id": "start",
                    "text": "Halt.",
                    "choices": [{"text": "Show the [token]", "next": "done"}],
                }
            ],
        },
    )
    ink = render(tree, "ink")
    assert "* [Show the token] -> END" in ink


def test_dialogue_rejects_a_dangling_link_and_extra_fields() -> None:
    broken = _load("well.json")
    broken["nodes"][0]["choices"][0]["next"] = "cellar"
    with pytest.raises(OutputError, match="unknown node cellar"):
        validate("dialogue", broken)
    broken = _load("well.json")
    broken["copyright"] = "someone else"
    with pytest.raises(OutputError, match="unexpected fields"):
        validate("dialogue", broken)


def test_dialogue_requires_start_and_unique_ids() -> None:
    with pytest.raises(OutputError, match="start"):
        validate(
            "dialogue",
            {
                "title": "Gate",
                "speaker": "Guard",
                "nodes": [{"id": "hello", "text": "Halt.", "choices": []}],
            },
        )
    with pytest.raises(OutputError, match="repeated"):
        validate(
            "dialogue",
            {
                "title": "Gate",
                "speaker": "Guard",
                "nodes": [
                    {"id": "start", "text": "Halt.", "choices": []},
                    {"id": "start", "text": "Halt again.", "choices": []},
                ],
            },
        )


def test_empty_prompt_and_unknown_kind() -> None:
    with pytest.raises(UserError, match="empty"):
        user_prompt("dialogue", "   ")
    with pytest.raises(UserError):
        schema_for("sprite")


def test_schema_is_strict_and_bounded() -> None:
    name, schema = schema_for("dialogue")
    assert name == "dialogue_tree"
    assert schema["additionalProperties"] is False
    assert schema["properties"]["nodes"]["maxItems"] == 8
    node = schema["properties"]["nodes"]["items"]
    assert node["additionalProperties"] is False
    assert node["properties"]["choices"]["maxItems"] == 4
    _, item_schema = schema_for("item")
    assert item_schema["required"] == ["name", "summary", "description", "flavor"]
    _, quest_schema = schema_for("quest")
    assert quest_schema["properties"]["stages"]["maxItems"] == 6


def test_whitespace_in_a_line_is_collapsed() -> None:
    item = validate(
        "item",
        {
            "name": "Rusty Key",
            "summary": "A small   iron\nkey.",
            "description": "It still turns.",
            "flavor": "Mind the lock.",
        },
    )
    assert item.summary == "A small iron key."


class _ScriptedClient:
    def __init__(self) -> None:
        self.kwargs: dict = {}

    def complete_json(self, **kwargs: object) -> object:
        self.kwargs = kwargs
        from grok_asset_helper.client import Completion

        return Completion(data=_load("well.json"), model="grok-4.7", input_tokens=3, output_tokens=4)


def test_generate_sends_the_dialogue_schema_and_validates() -> None:
    client = _ScriptedClient()
    document, completion = generate(
        client,  # type: ignore[arg-type]
        "dialogue",
        "  a dry well  ",
        model="grok-4.7",
        effort="low",
        max_output_tokens=4096,
    )
    assert document.speaker == "Mara"  # type: ignore[attr-defined]
    assert completion.output_tokens == 4
    assert client.kwargs["schema_name"] == "dialogue_tree"
    assert "a dry well" in client.kwargs["user"]
    assert "published game" in client.kwargs["system"]


def test_cli_writes_ink_and_reports_usage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XAI_API_KEY", "test-key-not-real")

    class _Client:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            assert _kwargs["base_url"] == "https://api.x.ai/v1"

        def complete_json(self, **_kwargs: object) -> object:
            from grok_asset_helper.client import Completion

            return Completion(
                data=_load("item.json"),
                model="grok-4.7",
                input_tokens=11,
                output_tokens=22,
            )

    monkeypatch.setattr("grok_asset_helper.cli.XAIClient", _Client)
    destination = tmp_path / "nested" / "key.ink"
    code = main(
        [
            "dialogue",
            "a rusty key",
            "--kind",
            "item",
            "--format",
            "ink",
            "-o",
            str(destination),
        ]
    )
    captured = capsys.readouterr()
    assert code == 0
    assert destination.read_text(encoding="utf-8") == ITEM_INK
    assert "test-key-not-real" not in destination.read_text(encoding="utf-8")
    assert f"wrote {destination}" in captured.out
    assert "11 input tokens, 22 output tokens" in captured.err


def test_cli_prints_json_to_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XAI_API_KEY", "test-key-not-real")

    class _Client:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            return None

        def complete_json(self, **_kwargs: object) -> object:
            from grok_asset_helper.client import Completion

            return Completion(data=_load("well.json"), model="grok-4.7", input_tokens=1, output_tokens=2)

    monkeypatch.setattr("grok_asset_helper.cli.XAIClient", _Client)
    code = main(["dialogue", "a dry well"])
    captured = capsys.readouterr()
    assert code == 0
    assert json.loads(captured.out)["title"] == "The Dry Well"
    assert "test-key-not-real" not in captured.out


def test_cli_missing_key_does_not_touch_the_network(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    code = main(["dialogue", "a dry well"])
    captured = capsys.readouterr()
    assert code == 2
    assert "XAI_API_KEY" in captured.err


def test_cli_help() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
