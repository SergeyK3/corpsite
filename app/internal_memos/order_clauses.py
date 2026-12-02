"""Numbered Russian clauses and their relationship to a later order version."""
from __future__ import annotations

import re
from typing import Any

_NUMBERED = re.compile(r"^\s*(?P<number>\d+(?:\.\d+)*)(?:\.|\))\s+(?P<text>\S.*)$")
_END = re.compile(r"^\s*(?:Приложени[ея]:|Директор\b|С приказом ознакомлены:)", re.IGNORECASE)


def extract_clauses(texts: list[str]) -> list[dict[str, str]]:
    """Keep the exact wording while joining wrapped lines of one numbered clause."""
    clauses: list[dict[str, str]] = []
    for body in texts:
        number: str | None = None
        lines: list[str] = []

        def flush() -> None:
            if number and lines:
                clauses.append({"number": number, "text": "\n".join(lines)})

        for raw in body.splitlines():
            line = raw.strip()
            match = _NUMBERED.match(line)
            if match:
                flush()
                number = match.group("number")
                lines = [match.group("text")]
            elif number and _END.match(line):
                flush()
                number, lines = None, []
                break
            elif number and line:
                lines.append(line)
        flush()
    return clauses


def binding_state(binding: dict[str, Any] | None, clauses: list[dict[str, str]]) -> dict[str, Any]:
    if binding is None:
        return {"status": "UNBOUND", "suggested": None}
    number, wording = binding["clause_number"], binding["clause_text"]
    if any(item["number"] == number and item["text"] == wording for item in clauses):
        return {"status": "CURRENT", "suggested": {"number": number, "text": wording}}
    same_wording = [item for item in clauses if item["text"] == wording]
    if len(same_wording) == 1:
        return {"status": "RENUMBERED", "suggested": same_wording[0]}
    same_number = [item for item in clauses if item["number"] == number]
    if len(same_number) == 1:
        return {"status": "CHANGED", "suggested": same_number[0]}
    return {"status": "REMOVED", "suggested": None}
