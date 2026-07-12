"""Tests for firestore/writer.py."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from pipeline.trust_score import (
    RecommendationTrustScore,
    ScoreComponents,
    TopicTrustScores,
    TrustScoresArtifact,
)
from firestore.writer import (
    DEFAULT_STALENESS_THRESHOLD,
    build_corpus_health,
    load_trust_scores,
    topic_document_id,
    write_trust_scores,
)


def _artifact() -> TrustScoresArtifact:
    return TrustScoresArtifact(
        generated_at=datetime(2026, 7, 12, tzinfo=UTC),
        ingestion_path="ingestion/data/raw_recommendations.json",
        classified_pairs_path="pipeline/data/classified_pairs.json",
        formula_version="1.0",
        topic_count=1,
        topics=[
            TopicTrustScores(
                topic="Colorectal Cancer Screening",
                current_score=87.0,
                history=[
                    RecommendationTrustScore(
                        record_id="prior",
                        population="Adults 50-75",
                        grade="A",
                        publication_date=date(2016, 6, 15),
                        is_current=False,
                        trust_score=55.0,
                        components=ScoreComponents(
                            final_score=55.0,
                            is_superseded=True,
                            supersession_penalty=50.0,
                        ),
                    ),
                    RecommendationTrustScore(
                        record_id="current",
                        population="Adults 45-75",
                        grade="A",
                        publication_date=date(2021, 5, 18),
                        is_current=True,
                        trust_score=87.0,
                        components=ScoreComponents(final_score=87.0),
                    ),
                ],
            )
        ],
    )


def test_topic_document_id_is_stable_slug():
    assert topic_document_id("Breast Cancer Screening") == "breast-cancer-screening"


def test_build_corpus_health_counts_superseded_above_threshold():
    health = build_corpus_health(_artifact(), staleness_threshold=60.0)
    assert health.average_trust_score == 87.0
    assert health.superseded_above_threshold_count == 0
    assert health.superseded_count == 1
    assert health.topic_count == 1
    assert health.recommendation_count == 2


def test_build_corpus_health_flags_high_scoring_superseded_records():
    artifact = _artifact()
    artifact.topics[0].history[0].trust_score = 65.0
    artifact.topics[0].history[0].components.final_score = 65.0

    health = build_corpus_health(artifact, staleness_threshold=60.0)
    assert health.superseded_above_threshold_count == 1


def test_write_trust_scores_upserts_topic_and_health_documents():
    artifact = _artifact()
    db = MagicMock()
    trust_batch = MagicMock()
    changelog_batch = MagicMock()
    db.batch.side_effect = [trust_batch, changelog_batch]

    topic_doc = MagicMock()
    topic_doc.get.return_value.exists = False
    db.collection.return_value.document.return_value = topic_doc
    db.collection.return_value.order_by.return_value.stream.return_value = []

    summary = write_trust_scores(
        artifact,
        db=db,
        staleness_threshold=DEFAULT_STALENESS_THRESHOLD,
    )

    assert summary.recommendations_written == 1
    assert summary.changelog_events_written == 1
    assert trust_batch.set.call_count == 3
    trust_batch.commit.assert_called_once()
    changelog_batch.commit.assert_called_once()

    topic_call = trust_batch.set.call_args_list[0]
    topic_payload = topic_call.args[1]
    assert topic_payload["topic"] == "Colorectal Cancer Screening"
    assert topic_payload["current_score"] == 87.0
    assert len(topic_payload["history"]) == 2

    health_call = trust_batch.set.call_args_list[1]
    health_payload = health_call.args[1]
    assert health_payload["average_trust_score"] == 87.0

    history_call = trust_batch.set.call_args_list[2]
    history_payload = history_call.args[1]
    assert history_payload["average_trust_score"] == 87.0
    assert "date" in history_payload


def test_write_trust_scores_writes_changelog_when_topic_state_changes():
    artifact = _artifact()
    db = MagicMock()
    trust_batch = MagicMock()
    changelog_batch = MagicMock()
    db.batch.side_effect = [trust_batch, changelog_batch]

    topic_doc = MagicMock()
    topic_doc.get.return_value.exists = True
    topic_doc.get.return_value.to_dict.return_value = {
        "current_score": 80.0,
        "history": [
            {
                "is_current": False,
                "components": {"is_superseded": False},
            },
            {"is_current": True, "components": {"is_superseded": False}},
        ],
    }
    db.collection.return_value.document.return_value = topic_doc
    db.collection.return_value.order_by.return_value.stream.return_value = []

    summary = write_trust_scores(artifact, db=db)
    assert summary.changelog_events_written == 2
    assert changelog_batch.set.call_count == 2
    changelog_batch.commit.assert_called_once()


def test_load_trust_scores_from_file(tmp_path: Path):
    artifact = _artifact()
    path = tmp_path / "trust_scores.json"
    path.write_text(artifact.model_dump_json(indent=2), encoding="utf-8")
    loaded = load_trust_scores(path)
    assert loaded.topic_count == 1
    assert loaded.topics[0].topic == "Colorectal Cancer Screening"
