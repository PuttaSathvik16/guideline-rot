"""Detect per-topic trust corpus changes between pipeline runs."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel

from pipeline.trust_score import TopicTrustScores, TrustScoresArtifact

SCORE_CHANGE_THRESHOLD = 0.5

CHANGE_TYPE_NEW_TOPIC = "new_topic"
CHANGE_TYPE_SCORE_CHANGE = "score_change"
CHANGE_TYPE_STATUS_CHANGE = "status_change"
CHANGE_TYPE_NO_CHANGES = "no_changes"


class ChangelogEvent(BaseModel):
    """Single changelog entry written to Firestore."""

    topic: str
    change_type: str
    old_value: str | None = None
    new_value: str | None = None
    timestamp: datetime


def derive_topic_status_from_history(history: list[dict[str, Any]]) -> str:
    """Mirror dashboard deriveWhy() for topic-level status labels."""
    if not history:
        return "No data"
    priors = [entry for entry in history if not entry.get("is_current")]
    if any(entry.get("components", {}).get("is_superseded") for entry in priors):
        return "Superseded prior guidance"
    if any(entry.get("is_current") for entry in history):
        return "Current"
    return "No version history"


def derive_topic_status(topic: TopicTrustScores) -> str:
    """Derive topic status from scored history entries."""
    history = [entry.model_dump(mode="json") for entry in topic.history]
    return derive_topic_status_from_history(history)


def topic_snapshot(topic: TopicTrustScores) -> dict[str, Any]:
    return {
        "current_score": float(topic.current_score),
        "status": derive_topic_status(topic),
    }


def previous_state_from_artifact(artifact: TrustScoresArtifact) -> dict[str, dict[str, Any]]:
    """Build a prior-run lookup table from a trust score artifact."""
    return {topic.topic: topic_snapshot(topic) for topic in artifact.topics}


def detect_changelog_events(
    artifact: TrustScoresArtifact,
    previous: dict[str, dict[str, Any]],
    *,
    run_timestamp: datetime | None = None,
    score_threshold: float = SCORE_CHANGE_THRESHOLD,
) -> list[ChangelogEvent]:
    """Compare the current artifact against a prior snapshot and emit changelog events."""
    ts = run_timestamp or datetime.now(UTC)
    events: list[ChangelogEvent] = []

    for topic in artifact.topics:
        prior = previous.get(topic.topic)
        if prior is None:
            events.append(
                ChangelogEvent(
                    topic=topic.topic,
                    change_type=CHANGE_TYPE_NEW_TOPIC,
                    old_value=None,
                    new_value=f"{topic.current_score:.1f}",
                    timestamp=ts,
                )
            )
            continue

        old_score = float(prior["current_score"])
        new_score = float(topic.current_score)
        if abs(new_score - old_score) >= score_threshold:
            events.append(
                ChangelogEvent(
                    topic=topic.topic,
                    change_type=CHANGE_TYPE_SCORE_CHANGE,
                    old_value=f"{old_score:.1f}",
                    new_value=f"{new_score:.1f}",
                    timestamp=ts,
                )
            )

        old_status = str(prior["status"])
        new_status = derive_topic_status(topic)
        if old_status != new_status:
            events.append(
                ChangelogEvent(
                    topic=topic.topic,
                    change_type=CHANGE_TYPE_STATUS_CHANGE,
                    old_value=old_status,
                    new_value=new_status,
                    timestamp=ts,
                )
            )

    if not events:
        events.append(
            ChangelogEvent(
                topic="",
                change_type=CHANGE_TYPE_NO_CHANGES,
                old_value=None,
                new_value="checked",
                timestamp=ts,
            )
        )

    return events
