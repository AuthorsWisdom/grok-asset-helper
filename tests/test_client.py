"""The xAI client, exercised with a fake transport and a stubbed urlopen."""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from email.message import EmailMessage
from pathlib import Path

import pytest

from grok_asset_helper.client import UrllibTransport, XAIClient, parse_json_object
from grok_asset_helper.errors import APIError, OutputError, UserError

FIXTURES = Path(__file__).parent / "fixtures"
SECRET = "test-key-not-real"


class FakeTransport:
    def __init__(self, status: int, payload: dict) -> None:
        self.status = status
        self.payload = payload
        self.calls: list[dict] = []

    def send(self, method: str, url: str, headers: dict[str, str], body: bytes | None) -> object:
        self.calls.append(
            {"method": method, "url": url, "headers": headers, "body": body}
        )
        raw = json.dumps(self.payload).encode("utf-8")

        class _Response:
            status = self.status
            body = raw

        return _Response()


def _envelope(text: str, *, status: str = "completed") -> dict:
    return {
        "id": "resp_test",
        "object": "response",
        "status": status,
        "model": "grok-4.7",
        "output": [
            {"type": "reasoning", "content": [{"type": "reasoning_text", "text": "skip me"}]},
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text}],
            },
        ],
        "usage": {"input_tokens": 120, "output_tokens": 80, "total_tokens": 200},
    }


def test_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    with pytest.raises(UserError, match="XAI_API_KEY"):
        XAIClient()


def test_blank_key_is_rejected() -> None:
    with pytest.raises(UserError):
        XAIClient(api_key="   ")


def test_complete_json_posts_a_stored_false_schema() -> None:
    document = json.loads((FIXTURES / "well.json").read_text(encoding="utf-8"))
    transport = FakeTransport(200, _envelope(json.dumps(document)))
    client = XAIClient(api_key=SECRET, base_url="https://api.x.ai/v1/", transport=transport)
    schema = {"type": "object", "additionalProperties": False, "properties": {}}

    completion = client.complete_json(
        model="grok-4.7",
        system="Be brief.",
        user="A dry well.",
        schema_name="dialogue_tree",
        schema=schema,
        effort="low",
        max_output_tokens=4096,
    )

    assert completion.data["speaker"] == "Mara"
    assert completion.input_tokens == 120
    assert completion.output_tokens == 80
    assert completion.usage_line() == "grok-4.7, 120 input tokens, 80 output tokens"
    call = transport.calls[0]
    assert call["method"] == "POST"
    assert call["url"] == "https://api.x.ai/v1/responses"
    assert call["headers"]["Authorization"] == f"Bearer {SECRET}"
    assert SECRET not in call["url"]
    body = json.loads(call["body"])
    assert SECRET not in call["body"].decode("utf-8")
    assert body["store"] is False
    assert body["model"] == "grok-4.7"
    assert body["reasoning"] == {"effort": "low"}
    assert body["max_output_tokens"] == 4096
    assert body["text"]["format"]["name"] == "dialogue_tree"
    assert body["text"]["format"]["strict"] is True
    assert body["text"]["format"]["schema"] == schema
    assert body["input"][0]["role"] == "system"
    assert body["input"][1]["content"] == "A dry well."


def test_prompt_token_alias_and_fenced_json() -> None:
    payload = _envelope('```json\n{"name": "Rusty Key"}\n```')
    payload["usage"] = {"prompt_tokens": 4, "completion_tokens": 5}
    payload["model"] = ""
    transport = FakeTransport(200, payload)
    client = XAIClient(api_key=SECRET, transport=transport)

    completion = client.complete_json(
        model="grok-4.7",
        system="s",
        user="u",
        schema_name="item_text",
        schema={"type": "object"},
    )

    assert completion.data == {"name": "Rusty Key"}
    assert completion.input_tokens == 4
    assert completion.output_tokens == 5
    assert completion.model == "grok-4.7"


def test_http_error_does_not_echo_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(request: urllib.request.Request, timeout: float = 0) -> None:
        assert request.get_method() == "POST"
        assert request.get_header("Authorization") == f"Bearer {SECRET}"
        message = json.dumps({"error": {"message": f"bad key {SECRET}"}}).encode("utf-8")
        raise urllib.error.HTTPError(
            request.full_url,
            401,
            "Unauthorized",
            EmailMessage(),
            io.BytesIO(message),
        )

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    client = XAIClient(api_key=SECRET, timeout=5)
    with pytest.raises(APIError, match="HTTP 401") as exc:
        client.complete_json(
            model="grok-4.7",
            system="s",
            user="u",
            schema_name="dialogue_tree",
            schema={"type": "object"},
        )
    assert SECRET not in str(exc.value)
    assert "[redacted]" in str(exc.value)


def test_urlopen_success_reads_the_body(monkeypatch: pytest.MonkeyPatch) -> None:
    body = json.dumps(_envelope('{"ok": true}')).encode("utf-8")

    class _Opened:
        status = 200

        def read(self) -> bytes:
            return body

        def __enter__(self) -> _Opened:
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda *_args, **_kwargs: _Opened())
    client = XAIClient(api_key=SECRET)
    completion = client.complete_json(
        model="grok-4.7",
        system="s",
        user="u",
        schema_name="dialogue_tree",
        schema={"type": "object"},
    )
    assert completion.data == {"ok": True}


def test_incomplete_status_is_an_api_error() -> None:
    transport = FakeTransport(200, _envelope("{}", status="incomplete"))
    client = XAIClient(api_key=SECRET, transport=transport)
    with pytest.raises(APIError, match="incomplete"):
        client.complete_json(
            model="grok-4.7",
            system="s",
            user="u",
            schema_name="dialogue_tree",
            schema={"type": "object"},
        )


def test_missing_text_is_an_output_error() -> None:
    transport = FakeTransport(200, {"status": "completed", "output": [{"type": "reasoning"}]})
    client = XAIClient(api_key=SECRET, transport=transport)
    with pytest.raises(OutputError, match="did not include any text"):
        client.complete_json(
            model="grok-4.7",
            system="s",
            user="u",
            schema_name="dialogue_tree",
            schema={"type": "object"},
        )


def test_non_json_body() -> None:
    class Broken:
        def send(self, *_args: object, **_kwargs: object) -> object:
            class _Response:
                status = 502
                body = b"<html>nope</html>"

            return _Response()

    client = XAIClient(api_key=SECRET, transport=Broken())
    with pytest.raises(APIError, match="HTTP 502"):
        client.complete_json(
            model="grok-4.7",
            system="s",
            user="u",
            schema_name="dialogue_tree",
            schema={"type": "object"},
        )


def test_parse_json_object_rejects_a_list() -> None:
    with pytest.raises(OutputError, match="not an object"):
        parse_json_object("[1, 2]")


def test_urllib_transport_turns_url_errors_into_api_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise urllib.error.URLError("name resolution failed")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(APIError, match="Could not reach"):
        UrllibTransport(1).send("POST", "https://api.x.ai/v1/responses", {}, b"{}")


def test_unknown_effort_is_rejected() -> None:
    client = XAIClient(api_key=SECRET, transport=FakeTransport(200, {}))
    with pytest.raises(UserError, match="effort"):
        client.complete_json(
            model="grok-4.7",
            system="s",
            user="u",
            schema_name="dialogue_tree",
            schema={"type": "object"},
            effort="none",
        )
