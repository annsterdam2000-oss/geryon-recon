"""Validation tests for task creation inputs."""

import sys
from pathlib import Path

import pytest
from pydantic import ValidationError


SERVER_DIR = Path(__file__).resolve().parents[1] / "server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from models import TaskReq  # noqa: E402


def test_task_request_normalizes_target_whitespace():
    task = TaskReq(task_type="domain", target="  example.org  ")

    assert task.task_type == "domain"
    assert task.target == "example.org"


@pytest.mark.parametrize(
    "target",
    [
        "",
        " ",
        "\t\n",
        "x" * 2049,
    ],
)
def test_task_request_rejects_blank_or_oversized_target(target):
    with pytest.raises(ValidationError):
        TaskReq(task_type="domain", target=target)


def test_task_request_rejects_empty_or_oversized_module_name():
    with pytest.raises(ValidationError):
        TaskReq(task_type="", target="example.org")
    with pytest.raises(ValidationError):
        TaskReq(task_type="x" * 97, target="example.org")
