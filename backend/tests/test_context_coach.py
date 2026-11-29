"""Safety and Structured Outputs tests for Phase 10 context extraction."""

import asyncio
import json
from datetime import date

import httpx
import pytest

from app.core.config import Settings
from app.modules.coach.context import (
    CheckInContextFacts,
    ContextCoachProviderError,
    OpenAICheckInContextCoach,
)


def _facts() -> CheckInContextFacts:
    return CheckInContextFacts(
        week_start=date(2026, 11, 30),
        timezone="Europe/Amsterdam",
        athlete_text="Zaterdag kan ik niet trainen. Ik ben licht vermoeid.",
    )


def test_context_coach_uses_strict_non_retained_output_without_tools() -> None:
    captured: httpx.Request | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured
        captured = request
        schema = json.loads(request.content)["text"]["format"]["schema"]
        if set(schema["required"]) != set(schema["properties"]):
            return httpx.Response(400)
        return httpx.Response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": json.dumps(
                                    {
                                        "blocked_dates": ["2026-12-05"],
                                        "fatigue_level": "low",
                                        "missed_workout_reasons": [],
                                        "possible_injury_disciplines": [],
                                        "agenda_context": [],
                                        "clarifying_questions": [],
                                    }
                                ),
                            }
                        ],
                    }
                ]
            },
        )

    async def exercise() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            coach = OpenAICheckInContextCoach(
                Settings(environment="test", openai_api_key="secret-key"),
                client=client,
            )
            candidate = await coach.extract(_facts())
            assert candidate.blocked_dates == (date(2026, 12, 5),)
            assert candidate.fatigue_level == "low"

    asyncio.run(exercise())

    assert captured is not None
    body = json.loads(captured.content)
    assert body["store"] is False
    assert body["text"]["format"]["strict"] is True
    fatigue = body["text"]["format"]["schema"]["properties"]["fatigue_level"]
    assert {"type": "null"} in fatigue["anyOf"]
    assert "tools" not in body
    assert json.loads(body["input"])["athlete_text"] == _facts().athlete_text


def test_context_coach_rejects_refusal() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "refusal", "refusal": "no"}],
                    }
                ]
            },
        )

    async def exercise() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            coach = OpenAICheckInContextCoach(
                Settings(environment="test", openai_api_key="secret-key"),
                client=client,
            )
            with pytest.raises(ContextCoachProviderError):
                await coach.extract(_facts())

    asyncio.run(exercise())
