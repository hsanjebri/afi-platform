"""A fake Anthropic Messages server for the guarantee tests, a sibling of `openai_fixtures.openai_handler`.

`anthropic_handler(behaviours)` is a `FakeHTTPServer` handler. It answers `POST /v1/messages` and picks the
behaviour by the JSON `model` field of the request. A behaviour is a string (`ok`, `reply:<text>`) or any
behaviour object of `fake_http_server` (`Respond`, `Hang`, `Sse`, ...). The key `"*"` is the default. Any
other path is a 404, so a request sent to the OpenAI path shows up as a failure. Fake values only.
"""
import json
from collections.abc import Callable, Mapping

from modules.inference.tests.fake_http_server import RecordedRequest, Respond, Sse


def _message(text: str) -> Respond:
    body = {"id": "msg_fake", "type": "message", "role": "assistant", "model": "claimed-other-model",
            "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
            "usage": {"input_tokens": 3, "output_tokens": 2}}
    return Respond(status=200, headers=(("Content-Type", "application/json"),), body=json.dumps(body).encode())


def _stream(text: str) -> Sse:
    half = max(1, len(text) // 2)
    events = [json.dumps({"type": "message_start", "message": {"usage": {"input_tokens": 3, "output_tokens": 1}}})]
    events += [json.dumps({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": part}})
               for part in (text[:half], text[half:]) if part]
    events.append(json.dumps({"type": "message_delta", "delta": {"stop_reason": "end_turn"},
                              "usage": {"output_tokens": 2}}))
    events.append(json.dumps({"type": "message_stop"}))
    return Sse(events=tuple(events))


def anthropic_handler(behaviours: Mapping[str, object]) -> Callable[[RecordedRequest], object]:
    def handle(request: RecordedRequest):
        if request.method != "POST" or request.path != "/v1/messages":
            return Respond(404)
        body = request.json if isinstance(request.json, dict) else {}
        behaviour = behaviours.get(str(body.get("model")), behaviours.get("*", "ok"))
        if not isinstance(behaviour, str):
            return behaviour
        text = behaviour[len("reply:"):] if behaviour.startswith("reply:") else "ok-reply"
        return _stream(text) if body.get("stream") else _message(text)

    return handle
