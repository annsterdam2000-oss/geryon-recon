import os
import shutil
import subprocess
import sys
from pathlib import Path


def test_agent_client_loads_server_env_before_importing_modules(tmp_path):
    root = Path(__file__).resolve().parents[1]
    agent_dir = tmp_path / "agent"
    modules_dir = agent_dir / "modules"
    server_dir = tmp_path / "server"
    modules_dir.mkdir(parents=True)
    server_dir.mkdir()

    shutil.copyfile(root / "agent" / "client.py", agent_dir / "client.py")
    (modules_dir / "__init__.py").write_text(
        "import os\n"
        "assert os.environ.get('GERYON_TEST_ENV_LOADED') == 'yes'\n"
        "assert os.environ.get('GERYON_EXIF_ALLOWED_DIR') == '/tmp/allowed-images'\n"
        "assert os.environ.get('GERYON_CONTACT_EMAIL') == 'test@example.org'\n"
        "class _SysInfo:\n"
        "    @staticmethod\n"
        "    def collect():\n"
        "        return {}\n"
        "sysinfo = _SysInfo()\n",
        encoding="utf-8",
    )
    (server_dir / ".env").write_text(
        "GERYON_TEST_ENV_LOADED=yes\n"
        "GERYON_EXIF_ALLOWED_DIR=/tmp/allowed-images\n"
        "GERYON_CONTACT_EMAIL=test@example.org\n",
        encoding="utf-8",
    )

    env = os.environ.copy()
    for key in ("GERYON_TEST_ENV_LOADED", "GERYON_EXIF_ALLOWED_DIR", "GERYON_CONTACT_EMAIL"):
        env.pop(key, None)

    subprocess.run(
        [sys.executable, "-c", "import client"],
        cwd=agent_dir,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
