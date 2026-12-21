# agent/client.py
# ☄ Arc Warden's split — клиент отщепляется, говорит с сервером, возвращается.
import platform
import socket
import time
import os
import uuid
import math
from collections import Counter
import getpass
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

# Load the shared server configuration before importing the modules package:
# exif.py and geo.py read their optional settings at import time.
dotenv_path = Path(__file__).resolve().parent.parent / "server" / ".env"
load_dotenv(dotenv_path=dotenv_path)

from modules import sysinfo

AGENT_VERSION = "2.0.0-dev"


class AgentRegistrationError(RuntimeError):
    """Raised when the server no longer recognizes this agent ID."""


class AgentAuthenticationError(RuntimeError):
    """Raised when the server rejects the configured API key."""


def _is_strong_api_token(value: str | None) -> bool:
    placeholders = {
        "change_this_to_a_long_random_secret",
        "replace_with_a_random_secret_at_least_32_characters",
        "changeme",
        "change-me",
        "secret",
        "password",
        "your_api_token_here",
    }
    if not value or len(value) < 32 or value.casefold() in placeholders:
        return False
    if any(character.isspace() for character in value):
        return False
    frequencies = Counter(value)
    if len(frequencies) < 12:
        return False
    if any(
        len(value) % period == 0 and value == value[:period] * (len(value) // period)
        for period in range(1, min(16, len(value) // 2) + 1)
    ):
        return False
    entropy = -sum(
        (count / len(value)) * math.log2(count / len(value))
        for count in frequencies.values()
    )
    return entropy >= 3.5


AGENT_CAPABILITIES = ["heartbeat", "module-version-advertisement", "task-envelope-v2", "result-envelope-v2", "lease-renewal"]


class ServerClient:
    def __init__(self, server_url: str, modules: list):
        self.server = server_url.rstrip("/") # убираем слэш в конце, если есть
        self.modules = modules
        self.bot_id = None
        self.agent_name = None
        self.meepo_num = None
        self._hardware_cache = None
        self._last_hardware_sent = 0.0

        # Берем обязательный токен из переменной окружения
        api_token = os.getenv("GERYON_API_TOKEN")
        if not _is_strong_api_token(api_token):
            raise RuntimeError(
                "Задай случайный GERYON_API_TOKEN длиной не менее 32 символов "
                "без пробелов и с достаточной энтропией в server/.env."
            )
        self.registration_headers = {"X-API-Key": api_token}
        self.headers = dict(self.registration_headers)

    def get_info(self):
        self._hardware_cache = sysinfo.collect()
        self._last_hardware_sent = time.monotonic()
        return {
            "hostname": socket.gethostname(),
            "os": f"{platform.system()} {platform.release()}",
            "user": (
                getpass.getuser()
                if os.getenv("GERYON_AGENT_SHARE_USERNAME", "false").strip().lower()
                in {"1", "true", "yes", "on"}
                else ""
            ),
            "modules": self.modules,
            "protocol_version": "2",
            "agent_version": AGENT_VERSION,
            "module_versions": {name: "legacy-1.x" for name in self.modules},
            "capabilities": AGENT_CAPABILITIES,
            "hardware": self._hardware_cache,
        }

    def register(self):
        info = self.get_info()
        while True:
            try:
                r = requests.post(f"{self.server}/register", json=info, headers=self.registration_headers, timeout=10)
                r.raise_for_status()
                data = r.json()
                self.bot_id = data["bot_id"]
                self.agent_name = data.get("agent_name", self.bot_id)
                self.meepo_num = data.get("meepo_num")
                self.protocol_version = data.get("agent_protocol_version", "1")
                issued_token = data.get("agent_token")
                self.headers = (
                    {"X-API-Key": issued_token}
                    if isinstance(issued_token, str) and issued_token
                    else dict(self.registration_headers)
                )
                print(f"[+] little {self.agent_name.lower()} registered "
                      f"modules={self.modules}")
                return self.bot_id
            except requests.HTTPError as exc:
                status = exc.response.status_code if exc.response is not None else None
                if status in {401, 403}:
                    raise AgentAuthenticationError(
                        "Agent registration rejected the API token; update server/.env."
                    ) from exc
                if status is not None and 400 <= status < 500:
                    raise RuntimeError(
                        f"Agent registration rejected (HTTP {status}); "
                        "check the advertised module versions."
                    ) from exc
                print(f"[!] register failed: {exc}, retry in 3s")
                time.sleep(3)
            except Exception as exc:
                print(f"[!] register failed: {exc}, retry in 3s")
                time.sleep(3)

    def heartbeat(self):
        """Шлём пульс; аппаратную телеметрию обновляем раз в 30 секунд."""
        payload = {}
        now = time.monotonic()
        if self._hardware_cache is None or now - self._last_hardware_sent >= 30:
            self._hardware_cache = sysinfo.collect()
            self._last_hardware_sent = now
            payload["hardware"] = self._hardware_cache
        r = requests.post(
            f"{self.server}/heartbeat/{self.bot_id}",
            json=payload if payload else None,
            headers=self.headers,
            timeout=10,
        )
        if r.status_code == 401 and getattr(self, "protocol_version", "1") == "2":
            raise AgentRegistrationError("server rejected this agent credential; registering a fresh agent")
        if r.status_code in {401, 403}:
            raise AgentAuthenticationError("Server rejected the configured API token")
        r.raise_for_status()
        data = r.json()
        if data.get("ok") is False and data.get("error") == "unknown bot":
            raise AgentRegistrationError("server no longer recognizes this agent ID")
        return data


    def next_task_v2(self):
        if not self.bot_id:
            raise RuntimeError("Agent is not registered")
        response = requests.post(
            f"{self.server}/api/v2/agents/{self.bot_id}/tasks/next",
            headers=self.headers,
            timeout=10,
        )
        if response.status_code == 404:
            raise AgentRegistrationError("server no longer recognizes this agent ID")
        if response.status_code == 401:
            raise AgentRegistrationError("server rejected this agent credential; registering a fresh agent")
        if response.status_code == 403:
            raise AgentAuthenticationError("Server rejected the agent protocol")
        response.raise_for_status()
        return response.json().get("task")

    def send_result_v2(self, task: dict, status: str, result: dict, error: str = ""):
        if not self.bot_id:
            raise RuntimeError("Agent is not registered")
        envelope = task["_v2"]
        errors = list(task.get("_module_errors") or [])
        if error and not errors:
            errors.append({
                "code": "module_execution_error",
                "message": str(error)[:2000],
            })
        canonical_status = status if status in {"success", "partial", "failed"} else ("failed" if status == "failed" else "success")
        payload = {
            "schema_version": "1",
            "result_id": str(uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"geryon-v2-result:{envelope['task_id']}:{self.bot_id}:{envelope['attempt']}",
            )),
            "task_id": envelope["task_id"],
            "agent_id": self.bot_id,
            "module": envelope["module"],
            "module_version": envelope["module_version"],
            "status": canonical_status,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "attempt": envelope["attempt"],
            "target": envelope["target"],
            "data": result or {},
            "sources": [],
            "errors": errors,
            "warnings": list(task.get("_module_warnings") or []),
        }
        for attempt in range(5):
            try:
                response = requests.post(
                    f"{self.server}/api/v2/agents/{self.bot_id}/results",
                    json=payload,
                    headers=self.headers,
                    timeout=15,
                )
                if response.status_code == 401:
                    raise AgentRegistrationError("server rejected this agent credential; registering a fresh agent")
                if response.status_code == 403:
                    raise AgentAuthenticationError("Server rejected the agent protocol")
                if response.status_code == 404:
                    try:
                        detail = response.json().get("detail")
                    except (ValueError, AttributeError):
                        detail = None
                    if detail == "Unknown agent":
                        raise AgentRegistrationError("server no longer recognizes this agent ID")
                    if detail == "Unknown task":
                        print(
                            f"[!] task {envelope['task_id']} was removed before its result arrived; "
                            "discarding the orphaned result"
                        )
                        return True
                    raise AgentRegistrationError("server returned 404 for the agent result endpoint")
                if 400 <= response.status_code < 500:
                    print(f"[!] canonical result rejected (HTTP {response.status_code}): {response.text[:500]}")
                    return False
                response.raise_for_status()
                acknowledgement = response.json()
                if not isinstance(acknowledgement, dict) or acknowledgement.get("ok") is not True:
                    print(f"[!] canonical result was not acknowledged: {response.text[:500]}")
                    return False
                print(f"[+] canonical result {envelope['task_id']} accepted")
                return True
            except (AgentRegistrationError, AgentAuthenticationError):
                raise
            except Exception as exc:
                print(f"[!] canonical result upload failed ({attempt + 1}/5): {exc}")
                if attempt < 4:
                    time.sleep(3)
        print(f"[X] result upload exhausted retries for {envelope['task_id']}")
        return False

    def send_result(self, task_id: str, status: str, result: dict, error: str = ""):
        max_retries = 5
        for attempt in range(max_retries):
            try:
                r = requests.post(
                    f"{self.server}/result",
                    json={
                        "task_id": task_id,
                        "bot_id": self.bot_id,
                        "status": status,
                        "result": result,
                        "error": error,
                    },
                    headers=self.headers,
                    timeout=10,
                )
                if r.status_code == 200:
                    acknowledgement = r.json()
                    if isinstance(acknowledgement, dict) and acknowledgement.get("ok") is True:
                        print(f"[+] result {task_id} sent successfully")
                        return True
                    print(f"[!] result {task_id} was not acknowledged: {r.text[:500]}")
                    return False
                if 400 <= r.status_code < 500:
                    print(f"[!] result rejected permanently (HTTP {r.status_code}): {r.text[:500]}")
                    return False
                print(f"[!] result send failed (HTTP {r.status_code}), retry {attempt+1}/{max_retries}")
            except Exception as e:
                print(f"[!] result send failed: {e}, retry {attempt+1}/{max_retries}")
            
            if attempt < max_retries - 1:
                time.sleep(3)
        
        print(f"[X] CRITICAL: Could not send result for task {task_id} after {max_retries} attempts")
        return False