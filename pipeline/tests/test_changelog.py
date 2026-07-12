"""Tests for pipeline/changelog.py."""

from __future__ import annotations

from datetime import UTC, date, datetime

from pipeline.changelog import (
    CHANGE_TYPE_NEW_TOPIC,
    CHANGE_TYPE_NO_CHANGES,
    CHANGE_TYPE_SCORE_CHANGE,
    CHANGE_TYPE_STATUS_CHANGE,
    detect_changelog_events,
    derive_topic_status,
    previous_state_from_artifact,
)
from pipeline.trust_score import (
    RecommendationTrustScore,
    ScoreComponents,
    TopicTrustScores,
    TrustScoresArtifact,
)


def _topic(
    *,
    topic: str = "Colorectal Cancer Screening",
    current_score: float = 87.0,
    superseded_prior: bool = False,
) -> TopicTrustScores:
    prior = RecommendationTrustScore(
        record_id="prior",
        population="Adults 50-75",
        grade="A",
        publication_date=date(2016, 6, 15),
        is_current=False,
        trust_score=55.0 if superseded_prior else 80.0,
        components=ScoreComponents(
            final_score=55.0 if superseded_prior else 80.0,
            is_superseded=superseded_prior,
            supersession_penalty=50.0 if superseded_prior else 0.0,
        ),
    )
    current = RecommendationTrustScore(
        record_id="current",
        population="Adults 45-75",
        grade="A",
        publication_date=date(2021, 5, 18),
        is_current=True,
        trust_score=current_score,
        components=ScoreComponents(final_score=current_score),
    )
    return TopicTrustScores(topic=topic, current_score=current_score, history=[prior, current])


def _artifact(*topics: TopicTrustScores) -> TrustScoresArtifact:
    return TrustScoresArtifact(
        generated_at=datetime(2026, 7, 12, tzinfo=UTC),
        ingestion_path="ingestion/data/raw_recommendations.json",
        classified_pairs_path="pipeline/data/classified_pairs.json",
        formula_version="1.0",
        topic_count=len(topics),
        topics=list(topics),
    )


def test_detect_new_topic():
    current = _artifact(_topic())
    events = detect_changelog_events(current, {}, run_timestamp=datetime(2026, 7, 12, tzinfo=UTC))
    assert len(events) == 1
    assert events[0].change_type == CHANGE_TYPE_NEW_TOPIC
    assert events[0].topic == "Colorectal Cancer Screening"


def test_detect_score_change_above_threshold():
    previous = previous_state_from_artifact(_artifact(_topic(current_score=80.0)))
    current = _artifact(_topic(current_score=87.0))
    events = detect_changelog_events(current, previous, run_timestamp=datetime(2026, 7, 12, tzinfo=UTC))
    assert any(e.change_type == CHANGE_TYPE_SCORE_CHANGE for e in events)
    score_event = next(e for e in events if e.change_type == CHANGE_TYPE_SCORE_CHANGE)
    assert score_event.old_value == "80.0"
    assert score_event.new_value == "87.0"


def test_ignore_score_change_below_threshold():
    previous = previous_state_from_artifact(_artifact(_topic(current_score=87.0)))
    current = _artifact(_topic(current_score=87.2))
    events = detect_changelog_events(current, previous, run_timestamp=datetime(2026, 7, 12, tzinfo=UTC))
    assert len(events) == 1
    assert events[0].change_type == CHANGE_TYPE_NO_CHANGES


def test_detect_status_change():
    previous = {
        "Colorectal Cancer Screening": {
            "current_score": 87.0,
            "status": "Current",
        }
    }
    current = _artifact(_topic(superseded_prior=True))
    assert derive_topic_status(current.topics[0]) == "Superseded prior guidance"
    events = detect_changelog_events(current, previous, run_timestamp=datetime(2026, 7, 12, tzinfo=UTC))
    assert any(e.change_type == CHANGE_TYPE_STATUS_CHANGE for e in events)
    status_event = next(e for e in events if e.change_type == CHANGE_TYPE_STATUS_CHANGE)
    assert status_event.old_value == "Current"
    assert status_event.new_value == "Superseded prior guidance"


def test_no_changes_emits_run_level_event():
    previous = previous_state_from_artifact(_artifact(_topic(current_score=87.0)))
    current = _artifact(_topic(current_score=87.0))
    events = detect_changelog_events(current, previous, run_timestamp=datetime(2026, 7, 12, tzinfo=UTC))
    assert len(events) == 1
    assert events[0].change_type == CHANGE_TYPE_NO_CHANGES
    assert events[0].topic == ""
    assert events[0].new_value == "checked"
