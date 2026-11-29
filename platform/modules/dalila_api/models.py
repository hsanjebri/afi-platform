"""The wire shapes of the integrator API: the guided flow's own models plus the refusal and SSE envelopes."""
from typing import Literal

from pydantic import BaseModel, ConfigDict

from modules.dalila_conversation.contract import ConverseReply, ConverseRequest, ResumeRequest

__all__ = ["ConverseReply", "ConverseRequest", "ErrorBody", "ResumeRequest", "StreamEvent"]


class ErrorBody(BaseModel):
    """A refusal: a fixed reason code and, for a 429, the code-computed Retry-After."""
    model_config = ConfigDict(extra="forbid")

    error: str
    retry_after: int | None = None


class StreamEvent(BaseModel):
    """One Server-Sent Event. `reply` carries the reply validated by the grounding gate; never raw model text."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    event: Literal["meta", "delta", "reply", "done", "error"]
    data: dict
