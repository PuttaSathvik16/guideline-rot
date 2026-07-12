"""Shared data models for ingested USPSTF recommendations."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

GradeLetter = Literal["A", "B", "C", "D", "I"]
RecordSource = Literal["api", "archived_seed"]


class NormalizedRecommendation(BaseModel):
    """One population-level USPSTF recommendation, current or historical."""

    record_id: str
    topic: str
    population: str
    grade: GradeLetter
    recommendation_text: str
    publication_date: date | None = None
    supersedes_reference: str | None = Field(
        default=None,
        description="record_id or human-readable label of a prior recommendation this one replaces",
    )
    is_current: bool = True
    source: RecordSource = "api"
    topic_year: str | None = None
    sex: str | None = None
    age_range: tuple[int | None, int | None] | None = None
    source_url: str | None = None
    api_specific_id: int | None = None
