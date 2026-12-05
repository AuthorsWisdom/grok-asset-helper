"""Errors a person can read. Messages never include the API key."""


class GrokAssetError(Exception):
    """A failure this program knows how to report."""

    exit_code = 1


class UserError(GrokAssetError):
    """The command, the prompt, or the environment is not usable."""

    exit_code = 2


class APIError(GrokAssetError):
    """The xAI API did not return a usable response."""


class OutputError(GrokAssetError):
    """The model replied, but the text was not usable game data."""
