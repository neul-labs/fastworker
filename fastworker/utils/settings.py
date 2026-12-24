"""Reading numeric settings from arguments and environment variables."""

import os
from typing import Optional, TypeVar

Number = TypeVar("Number", int, float)


def number_setting(
    name: str, value: Optional[Number], env: str, default: Number, minimum: int = 0
) -> Number:
    """Return ``value`` if given, else the environment variable ``env``, else ``default``.

    An explicit 0 counts as given.

    Raises:
        ValueError: If the result is below ``minimum``.
    """
    if value is None:
        value = type(default)(os.getenv(env, default))
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}, got {value}")
    return value
