"""A scripted `inference.decide` for the analysis tests: the probability of each answer is injected, never fixed."""
from modules.dalila_conversation import analysis_options
from modules.inference.contract import CallUsage, Decision, DecideRequest, NoModelAvailable

USAGE = CallUsage(provider="fake", model="fake.a", latency_ms=1, trace_id="t" * 8)


def decision_for(request: DecideRequest, *, pick: int = 0, probability: float = 0.9) -> Decision:
    """`pick` is the index of the chosen option; the rest of the mass is shared by the other options."""
    options = request.options
    rest = (1.0 - probability) / (len(options) - 1)
    probabilities = {option: (probability if i == pick else rest) for i, option in enumerate(options)}
    return Decision(task=request.task, choice=options[pick], probabilities=probabilities, usage=USAGE)


class FakeDecide:
    """Records every request; `probability` may be a number or a dict per task; `fail_task` raises for one task."""

    def __init__(self, probability: float | dict[str, float] = 0.9, *, fail_task: str | None = None) -> None:
        self.probability = probability
        self.fail_task = fail_task
        self.requests: list[DecideRequest] = []

    def __call__(self, request: DecideRequest) -> Decision:
        self.requests.append(request)
        if request.task == self.fail_task:
            raise NoModelAvailable("no model")
        p = self.probability[request.task] if isinstance(self.probability, dict) else self.probability
        return decision_for(request, probability=p)

    @property
    def tasks(self) -> list[str]:
        return [r.task for r in self.requests]


ALL_TASKS = list(analysis_options.TASKS.values())


def fake_ref(conversation_id: str):
    """Stands for the keyed reference of `identity` (its own tests cover the HMAC): stable per conversation."""
    import hashlib

    from modules.identity.contract import SessionRef
    return SessionRef(ref=hashlib.sha256(("test:" + conversation_id).encode()).hexdigest(), key_fp="abcd1234")
