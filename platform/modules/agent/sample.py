"""agent sample: a read-only tool that counts days between two dates, and the agent that wraps it.

It shows how a product agent declares its tools and routes, and it is what the end-to-end test runs.
The count is a deterministic calculation by code; the sample awards, approves, signs, notifies and
pays nothing. Its three task names are not in `registry.yaml`: a product registers its own.
"""
from datetime import date

from pydantic import BaseModel

from modules.agent.contract import AgentSpec, Route, ToolSpec


class DaysUntilInput(BaseModel):
    deadline: date  # from the question
    as_of: date  # from the context: the reference date, supplied by code


class DaysUntilOutput(BaseModel):
    deadline: date
    as_of: date
    days: int


def days_until(deadline: date, as_of: date) -> DaysUntilOutput:
    """Days from `as_of` to `deadline`: zero the same day, negative when the deadline is past."""
    return DaysUntilOutput(deadline=deadline, as_of=as_of, days=(deadline - as_of).days)


def days_until_tool() -> ToolSpec:
    return ToolSpec(
        name="days_until",
        description="Calcule le nombre de jours entre une date limite et une date de référence.",
        input_model=DaysUntilInput,
        output_model=DaysUntilOutput,
        func=days_until,
        level="internal",
        context_params=["as_of"],
        required_fields=["days"],
        labels={
            "deadline": {"fr": "Date limite", "ar": "الأجل"},
            "as_of": {"fr": "Date de référence", "ar": "تاريخ المرجع"},
            "days": {"fr": "Jours restants", "ar": "الأيام المتبقية"},
        },
    )


def sample_agent() -> AgentSpec:
    return AgentSpec(
        name="sample",
        route_task="agent.sample_route",
        bind_task="agent.sample_bind",
        draft_task="agent.sample_draft",
        routes=[
            Route(name="delai", description="Questions sur le nombre de jours restant avant une date limite.",
                  tools=["days_until"]),
            Route(name="hors_sujet", description="Toute autre question, sans rapport avec un délai.",
                  reply={"fr": "Cette question est hors du périmètre de cet assistant.",
                         "ar": "هذا السؤال خارج نطاق هذا المساعد."}),
        ],
        tools=[days_until_tool()],
        system_prompt="Tu réponds en une phrase courte aux questions sur le nombre de jours restant avant une date.",
    )
