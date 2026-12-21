import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _run_config_import(tmp_path, token):
    server_dir = tmp_path / "server"
    server_dir.mkdir(parents=True)
    shutil.copyfile(ROOT / "server" / "config.py", server_dir / "config.py")
    (server_dir / ".env").write_text("", encoding="utf-8")
    env = os.environ.copy()
    env["GERYON_API_TOKEN"] = token
    return subprocess.run(
        [sys.executable, "-c", "import config"],
        cwd=server_dir,
        env=env,
        capture_output=True,
        text=True,
    )


def test_server_rejects_long_but_low_entropy_api_tokens(tmp_path):
    for index, token in enumerate(("a" * 64, " " * 64, "abc123" * 8)):
        result = _run_config_import(tmp_path / str(index), token)
        assert result.returncode != 0
        assert "GERYON_API_TOKEN" in result.stderr


def test_server_accepts_random_looking_hex_api_token(tmp_path):
    token = secrets.token_hex(32)
    result = _run_config_import(tmp_path, token)
    assert result.returncode == 0, result.stderr
