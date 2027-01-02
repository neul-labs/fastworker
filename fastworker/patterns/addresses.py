"""Address calculation for the priority and result-query endpoints.

Every worker listens on four consecutive ports starting at the base
address, one per task priority, and the control plane answers result
queries on the next port after those. This module is the single place
that knows that layout.
"""

from typing import TYPE_CHECKING
from urllib.parse import urlparse

if TYPE_CHECKING:
    from fastworker.tasks.models import TaskPriority


def _parse_base_address(base_address: str) -> tuple[str, str, int]:
    """Split a base address into scheme, host and base port, with defaults."""
    parsed = urlparse(base_address)
    host = parsed.hostname or "127.0.0.1"
    base_port = parsed.port or 5555
    scheme = parsed.scheme or "tcp"
    return scheme, host, base_port


def priority_address(base_address: str, priority: "TaskPriority | str") -> str:
    """Return the address a task of the given priority is sent to."""
    scheme, host, base_port = _parse_base_address(base_address)
    priority_ports = {
        "critical": base_port,
        "high": base_port + 1,
        "normal": base_port + 2,
        "low": base_port + 3,
    }
    priority_name = priority.value if hasattr(priority, "value") else priority
    return f"{scheme}://{host}:{priority_ports[priority_name]}"


def result_query_address(base_address: str) -> str:
    """Return the address result queries and cancellations are sent to."""
    scheme, host, base_port = _parse_base_address(base_address)
    result_query_port = base_port + 4
    return f"{scheme}://{host}:{result_query_port}"
