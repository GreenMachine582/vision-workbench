"""Check that source text is valid Python, without running any of it."""

import ast
from dataclasses import dataclass

LIMIT = 200_000
"""The most characters it will parse."""


@dataclass(frozen=True)
class Problem:
    message: str
    line: int | None = None


def check(source: str) -> Problem | None:
    """What is wrong with `source`, or None when it parses."""
    if len(source) > LIMIT:
        return Problem(f"More than {LIMIT:,} characters, which is too much to check.")
    try:
        ast.parse(source)
    except SyntaxError as error:
        return Problem(error.msg, error.lineno)
    except (ValueError, RecursionError, MemoryError) as error:
        return Problem(f"Python can't parse this: {type(error).__name__}.")
    return None
