"""Request/response schemas and error helpers for the Alcovia tool service."""

from typing import Any, Literal
from pydantic import BaseModel, Field

ErrorCode = Literal["forbidden", "not_found", "invalid_request", "needs_clarification"]


class ToolError(Exception):
    """Domain error raised by tools or auth checks, mapped to the JSON error envelope."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code: ErrorCode = code
        self.message: str = message


class ToolCallRequest(BaseModel):
    """Standard request envelope for POST /tools/<tool_name>."""

    caller_id: str = Field(..., description="Authenticated caller ID (e.g. ST001, P001, C01)")
    role: str = Field(..., description="Authenticated caller role: teen, parent, or coach")
    args: dict[str, Any] = Field(default_factory=dict, description="Tool-specific arguments")


def ok_response(data: dict[str, Any]) -> dict[str, Any]:
    """Wrap tool output in the standard success envelope."""
    return {"ok": True, "data": data}


def error_response(code: ErrorCode, message: str) -> dict[str, Any]:
    """Wrap an error in the standard failure envelope."""
    return {"ok": False, "error": {"code": code, "message": message}}
