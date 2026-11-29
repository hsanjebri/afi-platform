"""Capture, at call time, the redacted text of one attempt for the Langfuse export (#20).

Runs where `Prepared.wire` exists: the strings read are the very ones that were scanned and sent, never the
caller's original text. The gate (`trace_gate.decide_text`) decides; a refusal keeps only its reason. Never
raises: a failure here is no payload, and a model call never depends on it.
"""
import logging
from collections.abc import Sequence

from modules.inference.meter import TracePayload
from modules.inference.protection import CallProtection
from modules.inference.registry import ModelEntry
from modules.inference.runtime import Runtime
from modules.inference.trace_gate import decide_text

log = logging.getLogger("afi.inference.trace")


def payload_for(rt: Runtime, protection: CallProtection, level: str, model: ModelEntry,
                reply: str | None, *, streamed: Sequence[str] | None = None) -> TracePayload | None:
    """The payload for the attempt on `model`, or None when nothing was prepared or capture is off."""
    if not rt.trace_enabled:
        return None
    try:
        if model.id not in protection.sent:
            return None
        prepared = protection.sent[model.id]
        local = prepared is None
        known, persons = protection.known_for_trace()
        wire = [] if prepared is None else list(prepared.wire)
        status = decide_text(level=level, local=local, known_values=known, persons=persons, texts=wire)
        if status != "exported":
            return TracePayload(text_status=status)
        output = reply if reply is not None else ("".join(streamed) if streamed else None)
        if output is not None:
            out_status = decide_text(level=level, local=local, known_values=known, persons=persons, texts=[output])
            if out_status != "exported":
                return TracePayload(input_text="\n".join(wire), text_status="output_withheld")
        return TracePayload(input_text="\n".join(wire), output_text=output, text_status="exported")
    except Exception:  # noqa: BLE001 - tracing never fails a call
        log.warning("trace capture failed")
        return None
