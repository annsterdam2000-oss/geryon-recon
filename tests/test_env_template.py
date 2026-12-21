from pathlib import Path


def test_env_example_is_a_parseable_environment_template():
    template = Path(__file__).resolve().parents[1] / ".env.example"
    text = template.read_text(encoding="utf-8")

    assert "GERYON_API_TOKEN=REPLACE_WITH_A_RANDOM_SECRET_AT_LEAST_32_CHARACTERS" in text
    assert "GERYON_SERVER_URL=http://127.0.0.1:5555" in text
    assert "def send_discord_embed" not in text
    assert "import requests" not in text
