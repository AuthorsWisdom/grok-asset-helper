"""A small client for the xAI Responses API.

The wire format follows the current text guide: POST /v1/responses, model
grok-4.7, structured output in text.format, and store set to false so a
one-shot placeholder is not kept on the server for 30 days.

https://docs.x.ai/developers/model-capabilities/text/generate-text
https://docs.x.ai/developers/model-capabilities/text/structured-outputs
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol

from grok_asset_helper.errors import APIError, OutputError, UserError

DEFAULT_BASE_URL = "https://api.x.ai/v1"
DEFAULT_TEXT_MODEL = "grok-4.7"
DEFAULT_IMAGE_MODEL = "grok-imagine-image-2.0"
EFFORTS = ("low", "medium", "high", "xhigh")
IMAGE_QUALITIES = ("low", "medium", "auto")
IMAGE_RESOLUTIONS = ("1k", "2k")
# cost_in_usd_ticks is 1e-10 USD, the same scale billing uses for unit prices.
USD_TICKS = 10_000_000_000


@dataclass(frozen=True)
class Completion:
    """One structured JSON object and the token counts the API reported."""

    data: dict
    model: str
    input_tokens: int | None
    output_tokens: int | None

    def usage_line(self) -> str:
        parts = [self.model]
        if self.input_tokens is not None:
            parts.append(f"{self.input_tokens} input tokens")
        if self.output_tokens is not None:
            parts.append(f"{self.output_tokens} output tokens")
        return ", ".join(parts)


@dataclass(frozen=True)
class ImageResult:
    """Raw bytes from /v1/images/generations, before pixel post-processing."""

    data: bytes
    model: str
    cost_usd: float | None

    def usage_line(self) -> str:
        if self.cost_usd is None:
            return f"{self.model}: image ready"
        return f"{self.model}: reported cost ${self.cost_usd:.4f}"


class Response:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self.body = body


class Transport(Protocol):
    def send(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
    ) -> Response:
        """Perform one HTTP request and return the status and body."""


class UrllibTransport:
    """The default transport. Tests substitute their own."""

    def __init__(self, timeout: float) -> None:
        self.timeout = timeout

    def send(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
    ) -> Response:
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return Response(response.status, response.read())
        except urllib.error.HTTPError as exc:
            payload = exc.read() if exc.fp is not None else b""
            return Response(exc.code, payload)
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            raise APIError(f"Could not reach the xAI API: {reason}") from exc


def load_api_key(api_key: str | None = None) -> str:
    """Read the key from the argument or from XAI_API_KEY.

    There is no flag for the key. A flag would land in shell history.
    """

    key = api_key if api_key is not None else os.environ.get("XAI_API_KEY")
    if key is None or key.strip() == "":
        raise UserError(
            "Set XAI_API_KEY to your xAI API key. "
            "This tool reads it from the environment and does not take it as a flag."
        )
    return key.strip()


class XAIClient:
    """Calls the official xAI HTTP API. The key stays in the Authorization header."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 180,
        transport: Transport | None = None,
    ) -> None:
        self.api_key = load_api_key(api_key)
        self.base_url = base_url.rstrip("/")
        self.transport = transport if transport is not None else UrllibTransport(timeout)

    def complete_json(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema_name: str,
        schema: dict,
        effort: str = "low",
        max_output_tokens: int = 4096,
    ) -> Completion:
        """Ask for one JSON object that matches schema.

        grok-4.7 reasons by default at high effort. Placeholder copy uses low
        unless the caller asks for more. max_output_tokens counts reasoning
        tokens as well as the JSON.
        """

        if effort not in EFFORTS:
            raise UserError(f"reasoning effort must be one of {', '.join(EFFORTS)}.")
        payload = {
            "model": model,
            "store": False,
            "reasoning": {"effort": effort},
            "max_output_tokens": max_output_tokens,
            "input": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": schema_name,
                    "schema": schema,
                    "strict": True,
                }
            },
        }
        body = self._post("/responses", payload)
        text = _output_text(body)
        data = parse_json_object(text)
        input_tokens, output_tokens = _token_counts(body)
        reported_model = body.get("model")
        used_model = reported_model if isinstance(reported_model, str) and reported_model else model
        return Completion(
            data=data,
            model=used_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    def generate_image(
        self,
        *,
        prompt: str,
        model: str = DEFAULT_IMAGE_MODEL,
        aspect_ratio: str = "1:1",
        resolution: str = "1k",
        quality: str = "low",
    ) -> ImageResult:
        """Generate one image. Placeholder sprites pin low quality and 1k.

        The image guide prices quality by what is served. Sending low and 1k
        keeps a placeholder on the cheap rate instead of leaving quality on
        auto. response_format is b64_json because the returned URLs are temporary.
        """

        if quality not in IMAGE_QUALITIES:
            raise UserError(f"image quality must be one of {', '.join(IMAGE_QUALITIES)}.")
        if resolution not in IMAGE_RESOLUTIONS:
            raise UserError(f"image resolution must be one of {', '.join(IMAGE_RESOLUTIONS)}.")
        payload = {
            "model": model,
            "prompt": prompt,
            "n": 1,
            "aspect_ratio": aspect_ratio,
            "resolution": resolution,
            "quality": quality,
            "response_format": "b64_json",
        }
        body = self._post("/images/generations", payload)
        images = body.get("data")
        if not isinstance(images, list) or not images or not isinstance(images[0], dict):
            raise OutputError("The image API did not return an image.")
        encoded = images[0].get("b64_json")
        if not isinstance(encoded, str) or not encoded.strip():
            raise OutputError(
                "The image API did not return base64 image data. "
                "This tool asks for response_format b64_json."
            )
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError) as exc:
            raise OutputError("The image API returned invalid base64.") from exc
        if not raw:
            raise OutputError("The image API returned an empty image.")
        reported_model = body.get("model")
        used_model = reported_model if isinstance(reported_model, str) and reported_model else model
        return ImageResult(data=raw, model=used_model, cost_usd=_image_cost(body))

    def _post(self, path: str, payload: dict) -> dict:
        raw = json.dumps(payload).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        response = self.transport.send("POST", f"{self.base_url}{path}", headers, raw)
        text = _decode_body(response.body)
        try:
            parsed = json.loads(text) if text else None
        except json.JSONDecodeError:
            parsed = None
        if response.status != 200 or not isinstance(parsed, dict):
            raise APIError(_failure_message(response.status, parsed, text, self.api_key))
        if parsed.get("error"):
            raise APIError(_failure_message(response.status, parsed, text, self.api_key))
        status_name = parsed.get("status")
        if status_name not in (None, "completed"):
            raise APIError(f"xAI API response status is {status_name}.")
        return parsed


def parse_json_object(text: str) -> dict:
    """Parse a JSON object, including a fenced ```json block."""

    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise OutputError(f"The model did not return JSON ({exc.msg}).") from exc
    if not isinstance(value, dict):
        raise OutputError("The model returned JSON that is not an object.")
    return value


def _output_text(payload: dict) -> str:
    output = payload.get("output")
    if not isinstance(output, list):
        raise OutputError("The API response did not include an output list.")
    chunks: list[str] = []
    for item in output:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        content = item.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if (
                isinstance(part, dict)
                and part.get("type") == "output_text"
                and isinstance(part.get("text"), str)
            ):
                chunks.append(part["text"])
    if not chunks:
        raise OutputError("The API response did not include any text.")
    return "".join(chunks)


def _token_counts(payload: dict) -> tuple[int | None, int | None]:
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return None, None
    return (
        _as_int(usage.get("input_tokens", usage.get("prompt_tokens"))),
        _as_int(usage.get("output_tokens", usage.get("completion_tokens"))),
    )


def _image_cost(payload: dict) -> float | None:
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return None
    ticks = usage.get("cost_in_usd_ticks")
    if type(ticks) is not int:
        return None
    return ticks / USD_TICKS


def _as_int(value: object) -> int | None:
    if type(value) is int:
        return value
    return None


def _decode_body(body: bytes) -> str:
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        return ""


def _failure_message(status: int, payload: object, raw: str, secret: str) -> str:
    detail = ""
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            detail = error["message"]
        elif isinstance(error, str):
            detail = error
    if not detail:
        detail = " ".join(raw.split())[:300]
    detail = _redact(detail, secret)
    if detail:
        return f"xAI API returned HTTP {status}: {detail}"
    return f"xAI API returned HTTP {status}."


def _redact(text: str, secret: str) -> str:
    if secret and secret in text:
        return text.replace(secret, "[redacted]")
    return text
