"""Bound session summary data before storing or displaying it."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Self

from project_sandbox_tui.sandbox import safe_session_text


@dataclass(frozen=True)
class ConfigChange:
    tree: str
    path: str
    kind: str
    quarantine: str = ""
    exec_keys: tuple[str, ...] = ()

    def line(self) -> str:
        detail = f"{self.path} ({self.kind})"
        if self.quarantine:
            detail += f" · quarantine: {self.quarantine}"
        if self.exec_keys:
            detail += f" · executable keys: {', '.join(self.exec_keys)}"
        return detail


def _texts(raw: object, limit: int) -> tuple[str, ...]:
    if isinstance(raw, (list, tuple)):
        return tuple(text for value in raw[:limit] if (text := safe_session_text(value)))
    return ()


def _count(raw: object) -> int:
    return raw if type(raw) is int and 0 <= raw <= 2**31 - 1 else 0


@dataclass(frozen=True)
class Findings:
    config_changes: tuple[ConfigChange, ...] = ()
    capture_status: str = ""
    finalization_status: str = ""
    cleanup_errors: tuple[str, ...] = ()
    workspace_path: str = ""
    omitted_changes: int = 0
    omitted_errors: int = 0

    @classmethod
    def from_summary(cls, summary: dict[str, Any]) -> Self:
        version = summary.get("schema_version")
        if type(version) is not int or version < 2:
            return cls()
        capture = summary.get("capture")
        fields = dict(summary)
        fields["capture_status"] = capture.get("status") if isinstance(capture, dict) else ""
        return cls.from_dict(fields)

    @classmethod
    def from_dict(cls, raw: object) -> Self:
        if not isinstance(raw, dict):
            return cls()
        changes = raw.get("config_changes")
        errors = raw.get("cleanup_errors")
        changes = changes if isinstance(changes, (list, tuple)) else []
        errors = errors if isinstance(errors, (list, tuple)) else []
        return cls(
            config_changes=tuple(
                ConfigChange(
                    safe_session_text(entry.get("tree")),
                    safe_session_text(entry.get("path")),
                    safe_session_text(entry.get("kind")),
                    safe_session_text(entry.get("quarantine")),
                    _texts(entry.get("exec_keys"), 50),
                )
                for entry in changes[:50]
                if isinstance(entry, dict)
            ),
            capture_status=safe_session_text(raw.get("capture_status")),
            finalization_status=safe_session_text(raw.get("finalization_status")),
            cleanup_errors=_texts(errors, 10),
            workspace_path=safe_session_text(raw.get("workspace_path")),
            omitted_changes=_count(raw.get("omitted_changes")) + max(0, len(changes) - 50),
            omitted_errors=_count(raw.get("omitted_errors")) + max(0, len(errors) - 10),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def uncaptured(self) -> str:
        if self.capture_status != "failed":
            return ""
        if self.workspace_path:
            return f"work not captured, workspace kept at {self.workspace_path}"
        return "work not captured"

    @property
    def note(self) -> str:
        parts = []
        count = len(self.config_changes) + self.omitted_changes
        if count:
            parts.append(f"{count} config change{'s' if count != 1 else ''}")
        if self.uncaptured:
            parts.append(self.uncaptured)
        if self.capture_status == "unknown":
            parts.append("capture could not be verified")
        if self.cleanup_errors or self.omitted_errors:
            parts.append("cleanup failed")
        elif self.finalization_status == "failed" and not self.uncaptured:
            parts.append("finalization failed")
        return " · ".join(parts)

    def config_lines(self) -> list[str]:
        lines = []
        for tree in dict.fromkeys(change.tree for change in self.config_changes):
            lines.append(tree)
            lines.extend(
                f"  {change.line()}" for change in self.config_changes if change.tree == tree
            )
        if self.omitted_changes:
            lines.append(f"{self.omitted_changes} additional config changes omitted")
        return lines

    def lines(self) -> list[str]:
        if not self.note:
            return []
        lines = [f"findings    {self.note}", *self.config_lines()]
        if self.capture_status:
            lines.append(f"Capture: {self.capture_status}")
        if self.finalization_status:
            lines.append(f"Finalization: {self.finalization_status}")
        lines.extend(f"Cleanup: {error}" for error in self.cleanup_errors)
        if self.omitted_errors:
            lines.append(f"{self.omitted_errors} additional cleanup errors omitted")
        return lines
