# agent/agent.py
# ☄ Each agent is a Meepo clone. One mind, many bodies.
import argparse
import threading
import time
import os
from pathlib import Path
from dotenv import load_dotenv

from client import AgentAuthenticationError, AgentRegistrationError, ServerClient
from modules import MODULE_FUNCS
from module_registry import build_agent_registry
from task_context import build_module_context
from geryon_core.constants import TASK_LEASE_SECONDS

# Загружаем .env из папки server (на уровень выше)
dotenv_path = Path(__file__).resolve().parent.parent / "server" / ".env"
load_dotenv(dotenv_path=dotenv_path)

# Берем URL из переменной, а если её нет — используем localhost
SERVER = os.getenv("GERYON_SERVER_URL", "http://127.0.0.1:5555")
HEARTBEAT_INTERVAL = 2

MODULE_REGISTRY = build_agent_registry()

MODULES = [
    "email",
    "email_reg",
    "domain",
    "domain_admin_scan",
    "ssh_check",
    "http_check",
    "ip",
    "phone",
    "person",
    "telegram",
    "geo",
    "exif",
]


def handle_task(client: ServerClient, task: dict):
    task_id = task["task_id"]
    task_type = task["task_type"]

    print(f"[>] task {task_id}: {task_type} -> "
          f"{task.get('target', task.get('url', ''))}")
    t0 = time.time()

    # Пока модуль выполняется, продолжаем сообщать серверу, что агент жив.
    # Сервер не выдаст вторую задачу: у этого агента уже заполнен current_task.
    heartbeat_stop = threading.Event()

    def keep_alive():
        while not heartbeat_stop.wait(HEARTBEAT_INTERVAL):
            try:
                client.heartbeat()
            except Exception as e:
                print(f"[!] keep-alive heartbeat failed: {e}")

    heartbeat_thread = threading.Thread(target=keep_alive, daemon=True)
    heartbeat_thread.start()

    try:
        func = MODULE_FUNCS.get(task_type)
        if func is None:
            status = "failed"
            result = {}
            error = f"unsupported task type: {task_type}"
        else:
            try:
                if task.get("_v2"):
                    context = build_module_context(task["_v2"], client.bot_id)
                    outcome = MODULE_REGISTRY.execute(task_type, context)
                    status = outcome.status
                    result = outcome.data
                    error = "; ".join(item.get("message", "") for item in outcome.errors)
                    task["_module_errors"] = outcome.errors
                    task["_module_warnings"] = outcome.warnings
                else:
                    if task_type == "http_check":
                        result = func(task)
                    else:
                        result = func(task["target"])
                    status = "failed" if result.get("error") else "done"
                    error = result.get("error", "")
            except Exception as e:
                status = "failed"
                result = {}
                error = str(e)
    finally:
        # Останавливаем пульс до отправки результата: сервер сначала должен
        # освободить current_task, и только следующий цикл запросит новую задачу.
        heartbeat_stop.set()
        heartbeat_thread.join()

    elapsed = round(time.time() - t0, 2)
    print(f"[=] task {task_id} -> {status} за {elapsed}с")
    if task.get("_v2"):
        accepted = client.send_result_v2(task, status, result, error)
        if not accepted:
            print(
                f"[X] result for {task_id} was not acknowledged; "
                "the agent will wait for the lease to expire before polling again"
            )
            return False
    else:
        accepted = client.send_result(task_id, status, result, error)
        if not accepted:
            print(
                f"[X] legacy result for {task_id} was not acknowledged; "
                "stopping this agent to avoid re-running the same task"
            )
            return False
    return True


def _wait_for_v2_lease_expiry(envelope: dict) -> bool:
    """Wait a full lease interval after the last heartbeat has stopped.

    The TaskEnvelope deadline is only the initial lease deadline. Heartbeats
    during module execution renew the server-side lease, but the current
    heartbeat response does not return the renewed deadline. Waiting from the
    stale envelope timestamp could therefore poll and renew the same task.
    """
    if not isinstance(envelope, dict) or not envelope.get("lease_expires_at"):
        return False
    time.sleep(TASK_LEASE_SECONDS + 0.5)
    return True

def agent_loop(fallback_name: str = "agent"):
    # Теперь SERVER берется из конфига сверху
    client = ServerClient(SERVER, MODULES)
    client.register()

    while True:
        try:
            if client.protocol_version == "2":
                client.heartbeat()
                envelope = client.next_task_v2()
                if envelope:
                    task = {
                        "task_id": envelope["task_id"],
                        "task_type": envelope["module"],
                        "target": envelope["target"]["value"],
                        **envelope.get("parameters", {}),
                        "_v2": envelope,
                    }
                    if task["task_type"] == "http_check" and not task.get("url"):
                        task["url"] = task["target"]
                    if not handle_task(client, task):
                        # Do not heartbeat or request the current task before its
                        # lease expires: either action could renew the old lease.
                        if not _wait_for_v2_lease_expiry(envelope):
                            print(
                                f"[X] cannot determine lease deadline for {task['task_id']}; "
                                "stopping this agent to avoid renewing an unacknowledged task"
                            )
                            return
                        # The next heartbeat lets the server expire/requeue the
                        # lease; next_task_v2 can then claim the retry.
                        continue
            else:
                data = client.heartbeat()
                if data.get("task") and not handle_task(client, data["task"]):
                    return
        except AgentAuthenticationError as exc:
            print(f"[{fallback_name}] [X] authentication failed: {exc}; stopping agent")
            return
        except AgentRegistrationError as exc:
            print(f"[{fallback_name}] [!] agent registration expired: {exc}; registering again")
            client.register()
        except Exception as e:
            print(f"[{fallback_name}] [!] heartbeat failed: {e}")
        time.sleep(HEARTBEAT_INTERVAL)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=1,
                        help="сколько агентов запустить (потоков)")
    args = parser.parse_args()

    if args.count <= 1:
        agent_loop("agent")
    else:
        threads = []
        for i in range(args.count):
            t = threading.Thread(
                target=agent_loop,
                args=(f"agent{i+1}",),
                daemon=True,
            )
            t.start()
            threads.append(t)
            time.sleep(0.3)
        print(f"[+] запущено {args.count} агентов")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            print("[!] остановлено")


if __name__ == "__main__":
    main()
