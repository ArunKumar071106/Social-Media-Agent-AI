"""Structured outputs the agents ask the model for."""

from functools import cache
from typing import Literal

from pydantic import BaseModel, Field, create_model

from app.platforms.specs import SPECS


class SearchPlan(BaseModel):
    searches: list[str]


class Finding(BaseModel):
    kind: Literal["trend", "competitor", "topic", "audience"]
    title: str
    summary: str
    source_ids: list[int] = Field(description="ids of the sources that support this finding")


class TimingHint(BaseModel):
    platform: str
    weekday: int = Field(ge=0, le=6, description="Monday is 0")
    hour: int = Field(ge=0, le=23, description="Hour in the brand's local time")
    reason: str


class ResearchBrief(BaseModel):
    summary: str
    findings: list[Finding]
    timing_hints: list[TimingHint]


class TopicScores(BaseModel):
    relevance: int = Field(ge=0, le=10, description="Fit with the campaign goal and brand")
    audience_fit: int = Field(ge=0, le=10)
    trend_strength: int = Field(ge=0, le=10, description="Strength of the evidence that this is timely")
    novelty: int = Field(ge=0, le=10, description="How different it is from recent content")
    effort: int = Field(ge=0, le=10, description="Production effort. 10 is hardest")


class TopicIdea(BaseModel):
    title: str
    angle: str
    pillar: str = Field(description="One of the brand topics, copied exactly")
    keywords: list[str]
    scores: TopicScores


class StrategyProposal(BaseModel):
    rationale: str
    topics: list[TopicIdea]


class MasterContent(BaseModel):
    title: str
    hook: str
    body: str
    caption: str
    video_script: str
    visual_brief: str


class ImprovedText(BaseModel):
    text: str


class ImprovedTags(BaseModel):
    hashtags: list[str]


class AltText(BaseModel):
    alt_text: str


class Suggestion(BaseModel):
    change: str
    reason: str
    impact: int = Field(ge=1, le=5)


class StyleSuggestion(BaseModel):
    rule: str
    reason: str
    edits: list[int]


class StyleSuggestions(BaseModel):
    rules: list[StyleSuggestion]


class SkillReview(BaseModel):
    suggestions: list[Suggestion]


class ClaimIssue(BaseModel):
    platform: str
    quote: str
    problem: str
    severity: Literal["error", "warning"] = Field(
        description="error: false or unsupported factual claim. warning: worth a human look"
    )


class QAReview(BaseModel):
    issues: list[ClaimIssue]


class InsightText(BaseModel):
    title: str
    body: str


class InsightList(BaseModel):
    insights: list[InsightText]


@cache
def variant_schema(platform: str) -> type[BaseModel]:
    fields = {}
    for f in SPECS[platform].fields:
        note = f.label
        if f.max_length:
            note += f", at most {f.max_length} characters"
        if f.help:
            note += f". {f.help}"
        fields[f.key] = (list[str] if f.kind == "list" else str, Field(description=note))
    return create_model(f"{platform.title()}Variant", **fields)
