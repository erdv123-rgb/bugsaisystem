"""AI construction recommendations grounded in a project's own data (Gemini via LangChain).

The model receives only the project's numbered facts (project_context.py) and must cite
the fact IDs each recommendation is based on. Every answer is then checked: a
recommendation citing no facts or unknown facts, or using a number that does not appear
in the facts it cites, is withheld. Recommendations are decision support only; nothing
here changes schedules, costs, progress or any other record.
"""

import asyncio
import hashlib
import re
import time
from dataclasses import dataclass, field
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from rag_backend.services.project_context import ProjectContext

MAX_RECOMMENDATIONS = 6
# Small whole numbers ("the next 2 days", "both") may appear without being in a fact.
_FREE_NUMBERS = frozenset(range(0, 11))
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_MAX_CACHED = 128

SYSTEM_PROMPT = (
    "You generate construction site recommendations for a Site Engineer and a Manager. "
    "You are not a chatbot and you do not answer questions. "
    "Use ONLY the numbered project facts provided. Do not use general knowledge to add facts. "
    "Never invent activities, task names, progress, accomplishment percentages, costs, deadlines, "
    "dependencies, manpower, equipment or weather values. Mention a construction activity only if it "
    "appears in the facts; when activity data is missing, refer to 'outdoor work' or 'indoor work' in general. "
    "Activity facts (A0, A1, ...) are the contractor's planned schedule, not records of what happened: never "
    "say that an activity is delayed, late, behind, on track or completed unless a fact states it. Use an "
    "activity's work setting only as stated; when it is 'not specified', do not guess whether it is indoor or outdoor. "
    "Every recommendation must list in 'basis' the IDs of the facts it relies on (for example W2, S1). "
    "Copy every number exactly as it appears in the cited facts. "
    "Recommendations are decision support: use wording such as 'consider' or 'review'; never say that "
    "work is stopped, cancelled or rescheduled, and never present a forecast as certain. "
    "If a useful recommendation would need data that is listed as missing, do not guess: add a short "
    "sentence to 'limitations' instead. Give at most "
    f"{MAX_RECOMMENDATIONS} recommendations, most important first, and none that is not supported by the facts."
)


class LlmRecommendation(BaseModel):
    title: str = Field(description="Short headline, at most 12 words.")
    recommendation: str = Field(description="One or two sentences of advice grounded in the cited facts.")
    category: Literal["weather", "schedule", "safety", "materials", "data"]
    priority: Literal["high", "medium", "low"]
    basis: list[str] = Field(description="IDs of the facts this recommendation is based on, e.g. ['W2', 'S1'].")


class LlmRecommendationSet(BaseModel):
    recommendations: list[LlmRecommendation]
    limitations: list[str] = Field(default_factory=list, description="What could not be considered because data is missing.")


class RecommendationUnavailableError(RuntimeError):
    """The model could not be reached or returned an unusable answer."""


@dataclass(frozen=True)
class Recommendation:
    title: str
    recommendation: str
    category: str
    priority: str
    basis: list[str]


@dataclass
class RecommendationResult:
    recommendations: list[Recommendation]
    limitations: list[str]
    withheld: int
    model: str
    generated_at: float
    reused: bool = False
    issues: list[str] = field(default_factory=list)


def facts_prompt(context: ProjectContext) -> str:
    lines = ["Project facts (the only permitted source):"]
    lines += [f"[{fact.id}] ({fact.label}) {fact.text}" for fact in context.facts]
    lines.append("")
    lines.append("Data that is NOT available for this project (do not assume anything about it):")
    lines += [f"- {item.label}: {item.reason}" for item in context.missing]
    lines.append("")
    lines.append("Return grounded recommendations for the coming days, citing fact IDs.")
    return "\n".join(lines)


def _numbers(text: str) -> set[float]:
    return {float(match) for match in _NUMBER.findall(text)}


def check_recommendation(item: LlmRecommendation, context: ProjectContext) -> str | None:
    """Why the recommendation cannot be traced to the facts, or None when it can."""
    basis = [fact_id.strip() for fact_id in item.basis if fact_id.strip()]
    if not basis:
        return "cites no project facts"
    unknown = sorted(set(basis) - context.fact_ids)
    if unknown:
        return f"cites unknown facts {', '.join(unknown)}"
    cited = " ".join(fact.text for fact in context.facts if fact.id in basis)
    allowed = _numbers(cited)
    for number in _numbers(f"{item.title} {item.recommendation}"):
        if number not in allowed and not (number.is_integer() and int(number) in _FREE_NUMBERS):
            return f"uses the value {number:g}, which is not in the cited facts"
    if not item.recommendation.strip() or not item.title.strip():
        return "is empty"
    return None


class RecommendationEngine:
    """Shared by the backend: one model client and a short cache per project and data."""

    def __init__(self, llm, *, model_name: str, timeout_seconds: float = 90.0, cache_seconds: float = 1800.0, clock=time.time) -> None:
        self.llm = llm
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds
        self.cache_seconds = cache_seconds
        self.clock = clock
        self._cache: dict[str, RecommendationResult] = {}

    @staticmethod
    def fingerprint(context: ProjectContext) -> str:
        return hashlib.sha256(f"{context.project_id}\n{facts_prompt(context)}".encode()).hexdigest()

    async def recommend(self, context: ProjectContext) -> RecommendationResult:
        key = self.fingerprint(context)
        cached = self._cache.get(key)
        if cached is not None and cached.generated_at + self.cache_seconds > self.clock():
            # The same project data within the cache period: the same answer, no new model call.
            return RecommendationResult(**{**cached.__dict__, "reused": True})

        messages = [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=facts_prompt(context))]
        try:
            structured = self.llm.with_structured_output(LlmRecommendationSet)
            answer = await asyncio.wait_for(asyncio.to_thread(structured.invoke, messages), self.timeout_seconds)
            if isinstance(answer, dict):
                answer = LlmRecommendationSet.model_validate(answer)
        except Exception as error:  # network, quota, timeout or an answer that is not the schema
            raise RecommendationUnavailableError(str(error) or type(error).__name__) from error
        if not isinstance(answer, LlmRecommendationSet):
            raise RecommendationUnavailableError("The model returned an unexpected answer.")

        kept: list[Recommendation] = []
        issues: list[str] = []
        for item in answer.recommendations:
            problem = check_recommendation(item, context)
            if problem is not None:
                issues.append(f"'{item.title.strip()[:80]}' {problem}")
                continue
            kept.append(Recommendation(item.title.strip(), item.recommendation.strip(), item.category, item.priority, sorted(set(b.strip() for b in item.basis if b.strip()))))
        result = RecommendationResult(
            recommendations=kept[:MAX_RECOMMENDATIONS],
            limitations=[text.strip() for text in answer.limitations if text.strip()][:6],
            withheld=len(issues),
            model=self.model_name,
            generated_at=self.clock(),
            issues=issues,
        )
        if len(self._cache) >= _MAX_CACHED:
            self._cache.pop(min(self._cache, key=lambda item: self._cache[item].generated_at))
        self._cache[key] = result
        return result
