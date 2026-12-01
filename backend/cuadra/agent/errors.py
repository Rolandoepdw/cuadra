"""Typed v2 agent failures that callers may branch on."""

from __future__ import annotations


class GuardrailViolation(RuntimeError):
    """The composed reply stayed unsafe after the correction retry."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"composed reply rejected by guardrails: {reason}")
