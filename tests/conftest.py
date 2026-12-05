"""Keep the suite offline. The xAI API is mocked at the HTTP boundary."""

from __future__ import annotations

import urllib.request

import pytest


@pytest.fixture(autouse=True)
def _block_http(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("tests must not call the network; mock the xAI API")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
