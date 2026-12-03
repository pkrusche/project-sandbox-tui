"""Format result reports for the run and queue detail views."""

from __future__ import annotations

import json
from typing import Any


def report_table(report: dict[str, Any]) -> str:
    """Show every JSON leaf as a field/value row, including empty containers.

    Nested field names use JSON Pointer escaping, and array indexes are numeric.
    Values are JSON-encoded so types and embedded control characters remain clear.
    """
    rows: list[tuple[str, str]] = []

    def visit(value: Any, path: str) -> None:
        if isinstance(value, dict) and value:
            for key, child in value.items():
                part = key.replace("~", "~0").replace("/", "~1")
                visit(child, f"{path}/{part}")
        elif isinstance(value, list) and value:
            for index, child in enumerate(value):
                visit(child, f"{path}/{index}")
        else:
            rows.append((path or "/", json.dumps(value, ensure_ascii=True)))

    visit(report, "")
    width = min(28, max(5, *(len(key) for key, _ in rows)))
    lines = ["result report", f"{'field':<{width}}  value", f"{'─' * width}  {'─' * 5}"]
    for key, value in rows:
        # Encode unusual field names so they cannot inject terminal controls or rows.
        key = key.encode("unicode_escape").decode("ascii")
        if len(key) > width:
            lines.extend((key, f"{'':<{width}}  {value}"))
        else:
            lines.append(f"{key:<{width}}  {value}")
    return "\n".join(lines)
