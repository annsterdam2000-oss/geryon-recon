"""Startup configuration rejects example and weak API credentials."""

import importlib
import os
import sys
from pathlib import Path

import pytest


SERVER_DIR = Path(__file__).resolve().parents[1] / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

VALID_TEST_TOKEN = "protocol-test-token-0123456789abcdef"
os.environ.setdefault("GERYON_API_TOKEN", VALID_TEST_TOKEN)
import config  # noqa: E402


@pytest.mark.parametrize(
    "token",
    [
        "change_this_to_a_long_random_secret",
        "changeme",
        "your_api_token_here",
        "short",
    ],
)
def test_config_rejects_placeholder_and_short_api_tokens(monkeypatch, token):
    monkeypatch.setenv("GERYON_API_TOKEN", token)

    with pytest.raises(RuntimeError, match="не менее 32 символов"):
        importlib.reload(config)

    # Restore a valid value so later tests importing config see a usable module.
    monkeypatch.setenv("GERYON_API_TOKEN", VALID_TEST_TOKEN)
    importlib.reload(config)


def test_config_accepts_a_long_custom_api_token(monkeypatch):
    token = "a-custom-random-looking-token-0123456789"
    monkeypatch.setenv("GERYON_API_TOKEN", token)

    importlib.reload(config)

    assert config.API_TOKEN == token
