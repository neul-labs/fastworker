"""Test cases for the priority and result-query address helpers."""

import pytest

from fastworker.patterns.addresses import priority_address, result_query_address
from fastworker.tasks.models import TaskPriority


@pytest.mark.parametrize(
    "priority,expected",
    [
        (TaskPriority.CRITICAL, "tcp://127.0.0.1:5555"),
        (TaskPriority.HIGH, "tcp://127.0.0.1:5556"),
        (TaskPriority.NORMAL, "tcp://127.0.0.1:5557"),
        (TaskPriority.LOW, "tcp://127.0.0.1:5558"),
        ("critical", "tcp://127.0.0.1:5555"),
        ("high", "tcp://127.0.0.1:5556"),
        ("normal", "tcp://127.0.0.1:5557"),
        ("low", "tcp://127.0.0.1:5558"),
    ],
)
def test_priority_address_each_priority(priority, expected):
    """Each priority maps to its own port, starting at the base port."""
    assert priority_address("tcp://127.0.0.1:5555", priority) == expected


def test_result_query_address():
    """Result queries go to the port after the four priority ports."""
    assert result_query_address("tcp://127.0.0.1:5555") == "tcp://127.0.0.1:5559"


def test_missing_port_defaults_to_5555():
    """A base address without a port uses 5555 as the base port."""
    assert priority_address("tcp://example.com", TaskPriority.HIGH) == "tcp://example.com:5556"
    assert result_query_address("tcp://example.com") == "tcp://example.com:5559"


def test_ipc_address():
    """An ipc:// base address keeps its scheme, as the inline copies did."""
    assert priority_address("ipc:///tmp/fastworker.sock", "normal") == "ipc://127.0.0.1:5557"
    assert result_query_address("ipc:///tmp/fastworker.sock") == "ipc://127.0.0.1:5559"
