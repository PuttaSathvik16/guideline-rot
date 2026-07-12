"""Unit tests for pipeline/trust_score.py."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from ingestion.models import NormalizedRecommendation
from pipeline.embed_and_classify import ClassifiedPair
from pipeline.trust_score import (
    AGE_PENALTY_MAX,
    GRADE_VOLATILITY_PENALTY,
    MAX_TRUST_SCORE,
    SUPERSEDED_PENALTY,
    compute_all_scores,
    compute_trust_score,
    save_trust_scores,
)


def test_no_history_scores_high():
    """A fresh, current recommendation with no supersession or grade change scores near 100."""
    components = compute_trust_score(
        publication_date=date(2026, 1, 1),
        is_superseded=False,
        has_grade_change=False,
        as_of=date(2026, 7, 1),
    )
    assert components.final_score >= 95.0
    assert components.supersession_penalty == 0.0
    assert components.grade_volatility_penalty == 0.0


def test_superseded_recommendation_scores_low():
    """Explicit supersession applies the heaviest penalty."""
    components = compute_trust_score(
        publication_date=date(2016, 1, 1),
        is_superseded=True,
        has_grade_change=False,
        as_of=date(2016, 1, 1),
    )
    expected = MAX_TRUST_SCORE - SUPERSEDED_PENALTY
    assert components.final_score == expected
    assert components.final_score <= 55.0


def test_grade_change_without_supersession_scores_in_between():
    """Grade volatility is penalized moderately but less than supersession."""
    components = compute_trust_score(
        publication_date=date(2024, 1, 1),
        is_superseded=False,
        has_grade_change=True,
        as_of=date(2024, 1, 1),
    )
    expected = MAX_TRUST_SCORE - GRADE_VOLATILITY_PENALTY
    assert components.final_score == expected
    assert 55.0 < components.final_score < 95.0


def test_age_penalty_is_capped():
    components = compute_trust_score(
        publication_date=date(1990, 1, 1),
        is_superseded=False,
        has_grade_change=False,
        as_of=date(2026, 1, 1),
    )
    assert components.age_penalty == AGE_PENALTY_MAX


def test_compute_all_scores_marks_superseded_from_reference_links(tmp_path: Path):
    ingestion_path = tmp_path / "raw.json"
    classified_path = tmp_path / "missing-classified.json"

    ingestion_path.write_text(
        json.dumps(
            {
                "records": [
                    NormalizedRecommendation(
                        record_id="prior-crc",
                        topic="Colorectal Cancer Screening",
                        population="Adults 50-75",
                        grade="A",
                        recommendation_text="Screen adults 50-75",
                        publication_date=date(2016, 6, 15),
                        is_current=False,
                        source="archived_seed",
                    ).model_dump(mode="json"),
                    NormalizedRecommendation(
                        record_id="current-crc",
                        topic="Colorectal Cancer Screening",
                        population="Adults 45-75",
                        grade="A",
                        recommendation_text="Screen adults 45-75",
                        publication_date=date(2021, 5, 18),
                        is_current=True,
                        supersedes_reference="prior-crc",
                        source="archived_seed",
                    ).model_dump(mode="json"),
                ]
            }
        ),
        encoding="utf-8",
    )

    topics = compute_all_scores(
        ingestion_path=ingestion_path,
        classified_pairs_path=classified_path,
        as_of=date(2026, 7, 1),
    )
    prior = next(item for item in topics[0].history if item.record_id == "prior-crc")
    assert prior.components.is_superseded is True
    assert prior.trust_score <= 55.0


def test_compute_all_scores_groups_by_topic(tmp_path: Path):
    ingestion_path = tmp_path / "raw.json"
    classified_path = tmp_path / "classified.json"

    ingestion_path.write_text(
        json.dumps(
            {
                "records": [
                    NormalizedRecommendation(
                        record_id="current-crc",
                        topic="Colorectal Cancer Screening",
                        population="Adults 45-75",
                        grade="A",
                        recommendation_text="Screen adults 45-75",
                        publication_date=date(2021, 5, 18),
                        is_current=True,
                        source="archived_seed",
                    ).model_dump(mode="json"),
                    NormalizedRecommendation(
                        record_id="prior-crc",
                        topic="Colorectal Cancer Screening",
                        population="Adults 50-75",
                        grade="A",
                        recommendation_text="Screen adults 50-75",
                        publication_date=date(2016, 6, 15),
                        is_current=False,
                        source="archived_seed",
                    ).model_dump(mode="json"),
                ]
            }
        ),
        encoding="utf-8",
    )

    classified_path.write_text(
        json.dumps(
            {
                "generated_at": "2026-07-12T00:00:00Z",
                "embedding_model": "gemini-embedding-2",
                "chat_model": "gemini-2.5-flash-lite",
                "input_path": str(ingestion_path),
                "similarity_threshold": 0.55,
                "pair_count": 1,
                "classification_counts": {"SUPERSEDES": 1},
                "pairs": [
                    ClassifiedPair(
                        topic="Colorectal Cancer Screening",
                        current_record_id="current-crc",
                        prior_record_id="prior-crc",
                        cosine_similarity=0.91,
                        current_population="Adults 45-75",
                        prior_population="Adults 50-75",
                        current_grade="A",
                        prior_grade="A",
                        current_text="Screen adults 45-75",
                        prior_text="Screen adults 50-75",
                        relationship="SUPERSEDES",
                        justification="The current statement lowers the starting age.",
                        classified_at="2026-07-12T00:00:00Z",
                    ).model_dump(mode="json")
                ],
            }
        ),
        encoding="utf-8",
    )

    topics = compute_all_scores(
        ingestion_path=ingestion_path,
        classified_pairs_path=classified_path,
        as_of=date(2026, 7, 1),
    )
    assert len(topics) == 1
    topic = topics[0]
    prior = next(item for item in topic.history if item.record_id == "prior-crc")
    current = next(item for item in topic.history if item.record_id == "current-crc")
    assert current.trust_score > prior.trust_score
    assert prior.trust_score <= 55.0
    assert topic.current_score == current.trust_score

    output_path = tmp_path / "trust_scores.json"
    save_trust_scores(
        topics,
        ingestion_path=ingestion_path,
        classified_pairs_path=classified_path,
        output_path=output_path,
    )
    saved = json.loads(output_path.read_text(encoding="utf-8"))
    assert saved["topic_count"] == 1
