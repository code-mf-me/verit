"""Structured Verit errors: machine code + node id + human prose."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


@dataclass
class VeritError(Exception):
    code: str
    message: str
    node: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    def __init__(self, code: str, message: str, node: str | None = None, detail: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.node = node
        self.detail = detail or {}

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "node": self.node, **self.detail}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True)
