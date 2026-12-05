"""NPC dialogue, item descriptions, and quest text.

The model always returns JSON. Ink and Yarn Spinner are rendered here, so
those files do not depend on the model inventing a second syntax.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from grok_asset_helper.client import Completion, XAIClient
from grok_asset_helper.errors import OutputError, UserError

MAX_NODES = 8
MAX_CHOICES = 4
MAX_STAGES = 6
MAX_REWARDS = 6
MAX_LINE = 240

_ID = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_RESERVED = {"END", "DONE"}

_SHARED = (
    "You write original placeholder text for an indie game that has not shipped. "
    "Invent names and places. Do not quote or imitate a published game, book, film, "
    "or franchise. Write in plain sentences. No markdown, no production notes, no stats."
)

SYSTEM = {
    "dialogue": (
        _SHARED
        + " The opening node id is start. A choice next is another node id, or END "
        "when the conversation stops. Keep each line short enough to fit a text box."
    ),
    "item": (
        _SHARED
        + " Describe one item a player could pick up. The flavor line is something "
        "an NPC might say about it, in quotation marks only if someone is speaking."
    ),
    "quest": (
        _SHARED
        + " Write a short quest. Stage ids are identifiers such as find_the_grate. "
        "The first stage is how the quest starts. Objectives are what the player does. "
        "Journal lines are what the quest log says."
    ),
}


@dataclass(frozen=True)
class Choice:
    text: str
    next: str


@dataclass(frozen=True)
class DialogueNode:
    id: str
    text: str
    choices: tuple[Choice, ...]


@dataclass(frozen=True)
class DialogueTree:
    title: str
    speaker: str
    nodes: tuple[DialogueNode, ...]


@dataclass(frozen=True)
class ItemText:
    name: str
    summary: str
    description: str
    flavor: str


@dataclass(frozen=True)
class QuestStage:
    id: str
    objective: str
    journal: str


@dataclass(frozen=True)
class QuestText:
    title: str
    giver: str
    summary: str
    stages: tuple[QuestStage, ...]
    rewards: tuple[str, ...]


Document = DialogueTree | ItemText | QuestText


def schema_for(kind: str) -> tuple[str, dict]:
    """Return the Responses API schema name and JSON schema for kind."""

    if kind == "dialogue":
        return "dialogue_tree", _dialogue_schema()
    if kind == "item":
        return "item_text", _item_schema()
    if kind == "quest":
        return "quest_text", _quest_schema()
    raise UserError("kind must be dialogue, item, or quest.")


def user_prompt(kind: str, prompt: str) -> str:
    text = prompt.strip()
    if not text:
        raise UserError("Give a short prompt. An empty prompt has nothing to write from.")
    if kind == "dialogue":
        return f"Write an NPC dialogue tree for this situation:\n{text}"
    if kind == "item":
        return f"Write an item description for:\n{text}"
    if kind == "quest":
        return f"Write a short quest for:\n{text}"
    raise UserError("kind must be dialogue, item, or quest.")


def generate(
    client: XAIClient,
    kind: str,
    prompt: str,
    *,
    model: str,
    effort: str,
    max_output_tokens: int,
) -> tuple[Document, Completion]:
    schema_name, schema = schema_for(kind)
    completion = client.complete_json(
        model=model,
        system=SYSTEM[kind],
        user=user_prompt(kind, prompt),
        schema_name=schema_name,
        schema=schema,
        effort=effort,
        max_output_tokens=max_output_tokens,
    )
    return validate(kind, completion.data), completion


def validate(kind: str, data: object) -> Document:
    if kind == "dialogue":
        return _validate_dialogue(data)
    if kind == "item":
        return _validate_item(data)
    if kind == "quest":
        return _validate_quest(data)
    raise UserError("kind must be dialogue, item, or quest.")


def render(document: Document, fmt: str) -> str:
    if fmt == "json":
        return json.dumps(to_json(document), indent=2, ensure_ascii=False) + "\n"
    if fmt == "ink":
        return _render_ink(document)
    if fmt == "yarn":
        return _render_yarn(document)
    raise UserError("format must be json, ink, or yarn.")


def to_json(document: Document) -> dict:
    if isinstance(document, DialogueTree):
        return {
            "kind": "dialogue",
            "title": document.title,
            "speaker": document.speaker,
            "nodes": [
                {
                    "id": node.id,
                    "text": node.text,
                    "choices": [{"text": choice.text, "next": choice.next} for choice in node.choices],
                }
                for node in document.nodes
            ],
        }
    if isinstance(document, ItemText):
        return {
            "kind": "item",
            "name": document.name,
            "summary": document.summary,
            "description": document.description,
            "flavor": document.flavor,
        }
    return {
        "kind": "quest",
        "title": document.title,
        "giver": document.giver,
        "summary": document.summary,
        "stages": [
            {"id": stage.id, "objective": stage.objective, "journal": stage.journal}
            for stage in document.stages
        ],
        "rewards": list(document.rewards),
    }


def _render_ink(document: Document) -> str:
    if isinstance(document, DialogueTree):
        return _ink_dialogue(document)
    if isinstance(document, ItemText):
        return _ink_item(document)
    return _ink_quest(document)


def _render_yarn(document: Document) -> str:
    if isinstance(document, DialogueTree):
        return _yarn_dialogue(document)
    if isinstance(document, ItemText):
        return _yarn_item(document)
    return _yarn_quest(document)


def _ink_dialogue(tree: DialogueTree) -> str:
    lines = [f"// {tree.title}", f"// speaker: {tree.speaker}", ""]
    for node in tree.nodes:
        lines.append(f"=== {node.id} ===")
        lines.append(node.text)
        if node.choices:
            for choice in node.choices:
                label = _ink_label(choice.text)
                target = "END" if choice.next == "END" else choice.next
                lines.append(f"* [{label}] -> {target}")
        else:
            lines.append("-> END")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _yarn_dialogue(tree: DialogueTree) -> str:
    blocks: list[str] = []
    for node in tree.nodes:
        lines = [f"title: {node.id}", "---", node.text]
        if node.choices:
            for choice in node.choices:
                lines.append(f"-> {choice.text}")
                if choice.next == "END":
                    lines.append("    <<stop>>")
                else:
                    lines.append(f"    <<jump {choice.next}>>")
        else:
            lines.append("<<stop>>")
        lines.append("===")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def _ink_item(item: ItemText) -> str:
    knot = _knot_name(item.name, set())
    lines = [
        f"// item: {item.name}",
        f"=== {knot} ===",
        item.summary,
        item.description,
        item.flavor,
        "-> END",
        "",
    ]
    return "\n".join(lines)


def _yarn_item(item: ItemText) -> str:
    knot = _knot_name(item.name, set())
    lines = [
        f"title: {knot}",
        "---",
        item.name,
        item.summary,
        item.description,
        item.flavor,
        "<<stop>>",
        "===",
        "",
    ]
    return "\n".join(lines)


def _ink_quest(quest: QuestText) -> str:
    lines = [f"// {quest.title}", f"// giver: {quest.giver}", f"// {quest.summary}", ""]
    last = len(quest.stages) - 1
    for index, stage in enumerate(quest.stages):
        lines.append(f"=== {stage.id} ===")
        lines.append(stage.objective)
        lines.append(stage.journal)
        if index == last:
            for reward in quest.rewards:
                lines.append(f"Reward: {reward}")
            lines.append("-> END")
        else:
            lines.append(f"-> {quest.stages[index + 1].id}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _yarn_quest(quest: QuestText) -> str:
    blocks: list[str] = []
    last = len(quest.stages) - 1
    for index, stage in enumerate(quest.stages):
        lines = [
            f"title: {stage.id}",
            "---",
            f"{quest.title}" if index == 0 else stage.objective,
        ]
        if index == 0:
            lines.append(quest.summary)
            lines.append(stage.objective)
        lines.append(stage.journal)
        if index == last:
            for reward in quest.rewards:
                lines.append(f"Reward: {reward}")
            lines.append("<<stop>>")
        else:
            lines.append(f"<<jump {quest.stages[index + 1].id}>>")
        lines.append("===")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def _ink_label(text: str) -> str:
    label = text.replace("[", "").replace("]", "").strip()
    return label or "Continue"


def _knot_name(title: str, used: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_").lower()
    if not base or not base[0].isalpha():
        base = f"n_{base}" if base else "node"
    name = base
    suffix = 2
    while name in used or name.upper() in _RESERVED:
        name = f"{base}_{suffix}"
        suffix += 1
    used.add(name)
    return name


def _dialogue_schema() -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["title", "speaker", "nodes"],
        "properties": {
            "title": {"type": "string", "minLength": 1, "maxLength": 80},
            "speaker": {"type": "string", "minLength": 1, "maxLength": 80},
            "nodes": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_NODES,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "text", "choices"],
                    "properties": {
                        "id": {"type": "string", "pattern": "^[A-Za-z_][A-Za-z0-9_]*$"},
                        "text": {"type": "string", "minLength": 1, "maxLength": MAX_LINE},
                        "choices": {
                            "type": "array",
                            "maxItems": MAX_CHOICES,
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["text", "next"],
                                "properties": {
                                    "text": {"type": "string", "minLength": 1, "maxLength": 120},
                                    "next": {
                                        "type": "string",
                                        "pattern": "^[A-Za-z_][A-Za-z0-9_]*$",
                                    },
                                },
                            },
                        },
                    },
                },
            },
        },
    }


def _item_schema() -> dict:
    line = {"type": "string", "minLength": 1, "maxLength": MAX_LINE}
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["name", "summary", "description", "flavor"],
        "properties": {
            "name": {"type": "string", "minLength": 1, "maxLength": 80},
            "summary": line,
            "description": {"type": "string", "minLength": 1, "maxLength": 400},
            "flavor": line,
        },
    }


def _quest_schema() -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["title", "giver", "summary", "stages", "rewards"],
        "properties": {
            "title": {"type": "string", "minLength": 1, "maxLength": 80},
            "giver": {"type": "string", "minLength": 1, "maxLength": 80},
            "summary": {"type": "string", "minLength": 1, "maxLength": MAX_LINE},
            "stages": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_STAGES,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "objective", "journal"],
                    "properties": {
                        "id": {"type": "string", "pattern": "^[A-Za-z_][A-Za-z0-9_]*$"},
                        "objective": {"type": "string", "minLength": 1, "maxLength": MAX_LINE},
                        "journal": {"type": "string", "minLength": 1, "maxLength": MAX_LINE},
                    },
                },
            },
            "rewards": {
                "type": "array",
                "maxItems": MAX_REWARDS,
                "items": {"type": "string", "minLength": 1, "maxLength": 120},
            },
        },
    }


def _validate_dialogue(data: object) -> DialogueTree:
    body = _object(data, "Dialogue")
    _reject_unknown(body, {"title", "speaker", "nodes"}, "Dialogue")
    title = _string(body, "title", 80)
    speaker = _string(body, "speaker", 80)
    raw_nodes = body.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes or len(raw_nodes) > MAX_NODES:
        raise OutputError(f"Dialogue needs 1 to {MAX_NODES} nodes.")
    nodes: list[DialogueNode] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_nodes):
        node = _node(raw, index)
        if node.id in seen:
            raise OutputError(f"Node id {node.id} is repeated.")
        seen.add(node.id)
        nodes.append(node)
    if nodes[0].id != "start":
        raise OutputError("The first node id must be start.")
    for node in nodes:
        for choice in node.choices:
            if choice.next != "END" and choice.next not in seen:
                raise OutputError(f"Node {node.id} links to unknown node {choice.next}.")
    return DialogueTree(title, speaker, tuple(nodes))


def _node(raw: object, index: int) -> DialogueNode:
    label = f"Node {index + 1}"
    body = _object(raw, label)
    _reject_unknown(body, {"id", "text", "choices"}, label)
    node_id = body.get("id")
    if not isinstance(node_id, str) or not _ID.match(node_id):
        raise OutputError(f"{label} has an invalid id.")
    if node_id.upper() in _RESERVED:
        raise OutputError(f"Node id {node_id} is reserved.")
    text = _string(body, "text", MAX_LINE)
    raw_choices = body.get("choices")
    if not isinstance(raw_choices, list) or len(raw_choices) > MAX_CHOICES:
        raise OutputError(f"Node {node_id} needs a list of at most {MAX_CHOICES} choices.")
    choices: list[Choice] = []
    for choice_index, choice in enumerate(raw_choices):
        choices.append(_choice(choice, node_id, choice_index))
    return DialogueNode(node_id, text, tuple(choices))


def _choice(raw: object, node_id: str, index: int) -> Choice:
    label = f"Node {node_id} choice {index + 1}"
    body = _object(raw, label)
    _reject_unknown(body, {"text", "next"}, label)
    text = _string(body, "text", 120)
    nxt = body.get("next")
    if not isinstance(nxt, str) or not _ID.match(nxt):
        raise OutputError(f"{label} has an invalid next id.")
    if nxt.upper() in _RESERVED:
        nxt = "END"
    return Choice(text, nxt)


def _validate_item(data: object) -> ItemText:
    body = _object(data, "Item")
    _reject_unknown(body, {"name", "summary", "description", "flavor"}, "Item")
    return ItemText(
        name=_string(body, "name", 80),
        summary=_string(body, "summary", MAX_LINE),
        description=_string(body, "description", 400),
        flavor=_string(body, "flavor", MAX_LINE),
    )


def _validate_quest(data: object) -> QuestText:
    body = _object(data, "Quest")
    _reject_unknown(body, {"title", "giver", "summary", "stages", "rewards"}, "Quest")
    title = _string(body, "title", 80)
    giver = _string(body, "giver", 80)
    summary = _string(body, "summary", MAX_LINE)
    raw_stages = body.get("stages")
    if not isinstance(raw_stages, list) or not raw_stages or len(raw_stages) > MAX_STAGES:
        raise OutputError(f"A quest needs 1 to {MAX_STAGES} stages.")
    stages: list[QuestStage] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_stages):
        stage_body = _object(raw, f"Stage {index + 1}")
        _reject_unknown(stage_body, {"id", "objective", "journal"}, f"Stage {index + 1}")
        stage_id = stage_body.get("id")
        if not isinstance(stage_id, str) or not _ID.match(stage_id):
            raise OutputError(f"Stage {index + 1} has an invalid id.")
        if stage_id.upper() in _RESERVED:
            raise OutputError(f"Stage id {stage_id} is reserved.")
        if stage_id in seen:
            raise OutputError(f"Stage id {stage_id} is repeated.")
        seen.add(stage_id)
        stages.append(
            QuestStage(
                id=stage_id,
                objective=_string(stage_body, "objective", MAX_LINE),
                journal=_string(stage_body, "journal", MAX_LINE),
            )
        )
    raw_rewards = body.get("rewards")
    if not isinstance(raw_rewards, list) or len(raw_rewards) > MAX_REWARDS:
        raise OutputError(f"Rewards must be a list of at most {MAX_REWARDS} strings.")
    rewards: list[str] = []
    for index, reward in enumerate(raw_rewards):
        if not isinstance(reward, str):
            raise OutputError(f"Reward {index + 1} must be a string.")
        text = " ".join(reward.split())
        if not text or len(text) > 120:
            raise OutputError(f"Reward {index + 1} must be 1 to 120 characters.")
        rewards.append(text)
    return QuestText(title, giver, summary, tuple(stages), tuple(rewards))


def _object(data: object, label: str) -> dict:
    if not isinstance(data, dict):
        raise OutputError(f"{label} must be a JSON object.")
    return data


def _reject_unknown(data: dict, allowed: set[str], label: str) -> None:
    extra = sorted(set(data) - allowed)
    if extra:
        raise OutputError(f"{label} has unexpected fields: {', '.join(extra)}.")


def _string(data: dict, key: str, max_len: int) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise OutputError(f"{key} must be a string.")
    text = " ".join(value.split())
    if not text:
        raise OutputError(f"{key} is empty.")
    if len(text) > max_len:
        raise OutputError(f"{key} is longer than {max_len} characters.")
    return text
