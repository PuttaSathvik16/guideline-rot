"""Deterministic Trust Decay Score for USPSTF recommendations.

Trust is expressed on a 0–100 scale where **100 means fully current and
trustworthy**. Penalties reduce the score when guidance is older, has been
explicitly superseded, or shows grade volatility across versions.

This module is intentionally rule-based (not LLM-scored) so portfolio readers
can audit every component.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

from pydantic import BaseModel

from ingestion.models import NormalizedRecommendation
from pipeline.embed_and_classify import ClassifiedPair, ClassifiedPairsArtifact

# --- Scoring constants (named weights, not magic numbers) ---

MAX_TRUST_SCORE = 100.0
MIN_TRUST_SCORE = 0.0

# Guidance loses credibility gradually as it ages, even without a formal
# supersession notice. USPSTF updates are infrequent, so we use a modest
# monthly decay with a cap to avoid over-penalizing still-relevant guidance.
AGE_PENALTY_PER_MONTH = 0.2
AGE_PENALTY_MAX = 30.0

# An explicit SUPERSEDES classification is the strongest stale-guidance
# signal in this prototype - it means a newer recommendation replaces the
# older one for the same clinical question.
SUPERSEDED_PENALTY = 50.0

# Grade changes (A/B/C/D/I) indicate shifting clinical certainty or direction.
# This is a moderate penalty because it signals meaningful change without the
# full weight of an explicit supersession judgment.
GRADE_VOLATILITY_PENALTY = 25.0

DEFAULT_INGESTION_PATH = (
    Path(__file__).resolve().parent.parent / "ingestion" / "data" / "raw_recommendations.json"
)
DEFAULT_CLASSIFIED_PATH = Path(__file__).resolve().parent / "data" / "classified_pairs.json"
DEFAULT_OUTPUT_PATH = Path(__file__).resolve().parent / "data" / "trust_scores.json"


class ScoreComponents(BaseModel):
    """Transparent breakdown of how a trust score was computed."""

    base_score: float = MAX_TRUST_SCORE
    age_penalty: float = 0.0
    supersession_penalty: float = 0.0
    grade_volatility_penalty: float = 0.0
    final_score: float = MAX_TRUST_SCORE
    months_since_publication: float = 0.0
    is_superseded: bool = False
    has_grade_change: bool = False


class RecommendationTrustScore(BaseModel):
    record_id: str
    population: str
    grade: str
    publication_date: date | None = None
    is_current: bool
    trust_score: float
    components: ScoreComponents


class TopicTrustScores(BaseModel):
    topic: str
    current_score: float
    history: list[RecommendationTrustScore]


class TrustScoresArtifact(BaseModel):
    generated_at: datetime
    ingestion_path: str
    classified_pairs_path: str
    formula_version: str = "1.0"
    topic_count: int
    topics: list[TopicTrustScores]


def months_since(publication_date: date | None, as_of: date | None = None) -> float:
    """Return fractional months between publication_date and as_of."""
    if publication_date is None:
        return 0.0
    reference = as_of or date.today()
    return max(0.0, (reference - publication_date).days / 30.4375)


def compute_trust_score(
    *,
    publication_date: date | None,
    is_superseded: bool,
    has_grade_change: bool,
    as_of: date | None = None,
) -> ScoreComponents:
    """Compute a single recommendation's Trust Decay Score.

    Formula (subtractive from MAX_TRUST_SCORE):
        final = 100
                - min(AGE_PENALTY_MAX, months * AGE_PENALTY_PER_MONTH)
                - (SUPERSEDED_PENALTY if superseded)
                - (GRADE_VOLATILITY_PENALTY if grade changed across versions)

    Reasoning:
    - **Age** captures slow trust erosion from the passage of time.
    - **Supersession** is the heaviest penalty because a newer statement
      explicitly replaces the older guidance.
    - **Grade volatility** is moderate because a changed letter grade signals
      clinical shift even when wording looks similar.
    """
    months = months_since(publication_date, as_of=as_of)
    age_penalty = min(AGE_PENALTY_MAX, months * AGE_PENALTY_PER_MONTH)
    supersession_penalty = SUPERSEDED_PENALTY if is_superseded else 0.0
    grade_penalty = GRADE_VOLATILITY_PENALTY if has_grade_change else 0.0

    final = MAX_TRUST_SCORE - age_penalty - supersession_penalty - grade_penalty
    final = max(MIN_TRUST_SCORE, min(MAX_TRUST_SCORE, round(final, 2)))

    return ScoreComponents(
        base_score=MAX_TRUST_SCORE,
        age_penalty=round(age_penalty, 2),
        supersession_penalty=supersession_penalty,
        grade_volatility_penalty=grade_penalty,
        final_score=final,
        months_since_publication=round(months, 2),
        is_superseded=is_superseded,
        has_grade_change=has_grade_change,
    )


def load_classified_pairs(path: Path = DEFAULT_CLASSIFIED_PATH) -> list[ClassifiedPair]:
    """Load classified recommendation pairs; returns empty list if file is missing."""
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    artifact = ClassifiedPairsArtifact.model_validate(payload)
    return artifact.pairs


def _flags_from_supersedes_references(
    records: list[NormalizedRecommendation],
) -> tuple[set[str], set[str]]:
    """Derive supersession flags from ingestion supersedes_reference links."""
    by_id = {record.record_id: record for record in records}
    superseded_ids: set[str] = set()
    grade_changed_ids: set[str] = set()

    for record in records:
        prior_id = record.supersedes_reference
        if not prior_id or prior_id not in by_id:
            continue
        prior = by_id[prior_id]
        superseded_ids.add(prior_id)
        if prior.grade != record.grade:
            grade_changed_ids.add(prior_id)
            grade_changed_ids.add(record.record_id)

    return superseded_ids, grade_changed_ids


def _flags_from_classified_pairs(
    pairs: list[ClassifiedPair],
) -> tuple[set[str], set[str]]:
    """Derive superseded and grade-change record IDs from LLM-classified pairs."""
    superseded_ids: set[str] = set()
    grade_changed_ids: set[str] = set()

    for pair in pairs:
        if pair.relationship in {"SUPERSEDES", "CONTRADICTS"}:
            superseded_ids.add(pair.prior_record_id)
        if pair.current_grade != pair.prior_grade:
            grade_changed_ids.add(pair.current_record_id)
            grade_changed_ids.add(pair.prior_record_id)

    return superseded_ids, grade_changed_ids


def _build_record_flags(
    records: list[NormalizedRecommendation],
    pairs: list[ClassifiedPair],
) -> tuple[set[str], set[str]]:
    """Merge ingestion reference links with classified-pair labels."""
    ref_superseded, ref_grade_changed = _flags_from_supersedes_references(records)
    pair_superseded, pair_grade_changed = _flags_from_classified_pairs(pairs)

    record_ids = {record.record_id for record in records}
    superseded_ids = (ref_superseded | pair_superseded) & record_ids
    grade_changed_ids = (ref_grade_changed | pair_grade_changed) & record_ids
    return superseded_ids, grade_changed_ids


def score_recommendation(
    record: NormalizedRecommendation,
    *,
    superseded_ids: set[str],
    grade_changed_ids: set[str],
    as_of: date | None = None,
) -> RecommendationTrustScore:
    """Score one recommendation using precomputed relationship flags."""
    is_superseded = record.record_id in superseded_ids
    has_grade_change = record.record_id in grade_changed_ids
    components = compute_trust_score(
        publication_date=record.publication_date,
        is_superseded=is_superseded,
        has_grade_change=has_grade_change,
        as_of=as_of,
    )
    return RecommendationTrustScore(
        record_id=record.record_id,
        population=record.population,
        grade=record.grade,
        publication_date=record.publication_date,
        is_current=record.is_current,
        trust_score=components.final_score,
        components=components,
    )


def compute_all_scores(
    *,
    ingestion_path: Path = DEFAULT_INGESTION_PATH,
    classified_pairs_path: Path = DEFAULT_CLASSIFIED_PATH,
    as_of: date | None = None,
) -> list[TopicTrustScores]:
    """Read ingestion + classification outputs and compute per-topic trust scores."""
    payload = json.loads(ingestion_path.read_text(encoding="utf-8"))
    records = [NormalizedRecommendation.model_validate(item) for item in payload["records"]]
    pairs = load_classified_pairs(classified_pairs_path)
    superseded_ids, grade_changed_ids = _build_record_flags(records, pairs)

    by_topic: dict[str, list[NormalizedRecommendation]] = {}
    for record in records:
        by_topic.setdefault(record.topic, []).append(record)

    topic_scores: list[TopicTrustScores] = []
    for topic in sorted(by_topic):
        topic_records = by_topic[topic]
        history = [
            score_recommendation(
                record,
                superseded_ids=superseded_ids,
                grade_changed_ids=grade_changed_ids,
                as_of=as_of,
            )
            for record in sorted(
                topic_records,
                key=lambda item: (item.publication_date or date.min, item.record_id),
            )
        ]
        current_scores = [entry.trust_score for entry in history if entry.is_current]
        current_score = min(current_scores) if current_scores else max(
            (entry.trust_score for entry in history), default=0.0
        )
        topic_scores.append(
            TopicTrustScores(
                topic=topic,
                current_score=round(current_score, 2),
                history=history,
            )
        )

    return topic_scores


def save_trust_scores(
    topics: list[TopicTrustScores],
    *,
    ingestion_path: Path = DEFAULT_INGESTION_PATH,
    classified_pairs_path: Path = DEFAULT_CLASSIFIED_PATH,
    output_path: Path = DEFAULT_OUTPUT_PATH,
) -> Path:
    artifact = TrustScoresArtifact(
        generated_at=datetime.now(UTC),
        ingestion_path=str(ingestion_path),
        classified_pairs_path=str(classified_pairs_path),
        topic_count=len(topics),
        topics=topics,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(artifact.model_dump_json(indent=2), encoding="utf-8")
    return output_path


def main() -> int:
    topics = compute_all_scores()
    output_path = save_trust_scores(topics)
    print(f"Saved trust scores for {len(topics)} topics to {output_path}")
    for topic in topics:
        print(f"  {topic.topic}: current_score={topic.current_score}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
