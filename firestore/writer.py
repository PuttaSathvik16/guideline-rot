"""Write trust score artifacts to Firestore on the Firebase Spark plan.

Uses firebase-admin with a service-account JSON file. Spark supports Firestore
without enabling billing; writes happen server-side via the Admin SDK.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import firebase_admin
from firebase_admin import credentials, firestore
from pydantic import BaseModel

from pipeline.changelog import (
    ChangelogEvent,
    derive_topic_status_from_history,
    detect_changelog_events,
)
from pipeline.trust_score import TrustScoresArtifact

logger = logging.getLogger(__name__)

RECOMMENDATIONS_COLLECTION = "recommendations"
CORPUS_HEALTH_COLLECTION = "corpus_health"
CORPUS_HEALTH_DOCUMENT_ID = "latest"
CORPUS_HEALTH_HISTORY_SUBCOLLECTION = "history"
CHANGELOG_COLLECTION = "changelog"
CHANGELOG_MAX_ENTRIES = 50

DEFAULT_TRUST_SCORES_PATH = (
    Path(__file__).resolve().parent.parent / "pipeline" / "data" / "trust_scores.json"
)
DEFAULT_STALENESS_THRESHOLD = 60.0


class FirestoreWriterError(RuntimeError):
    """Raised when Firestore writes cannot be completed."""


class CorpusHealthSummary(BaseModel):
    """Aggregate corpus health metrics written to Firestore."""

    average_trust_score: float
    superseded_above_threshold_count: int
    superseded_count: int
    average_guideline_age_months: float
    staleness_threshold: float
    topic_count: int
    recommendation_count: int
    run_timestamp: datetime
    source_generated_at: datetime
    formula_version: str


class WriteSummary(BaseModel):
    recommendations_written: int
    corpus_health_document_id: str
    trust_scores_path: str
    changelog_events_written: int = 0
    project_id: str | None = None


def _service_account_path() -> Path:
    raw = os.getenv("FIREBASE_SERVICE_ACCOUNT_PATH", "").strip()
    if not raw:
        raise FirestoreWriterError(
            "FIREBASE_SERVICE_ACCOUNT_PATH is not set. Download a service account JSON "
            "from Firebase Console > Project Settings > Service accounts. Spark plan "
            "works without a billing account."
        )
    path = Path(raw).expanduser()
    if not path.exists():
        raise FirestoreWriterError(f"Service account file not found: {path}")
    return path


def init_firestore_client() -> firestore.Client:
    """Initialize Firebase Admin SDK once and return a Firestore client."""
    if not firebase_admin._apps:
        service_account = _service_account_path()
        cred = credentials.Certificate(str(service_account))
        firebase_admin.initialize_app(cred)
    return firestore.client()


def topic_document_id(topic: str) -> str:
    """Create a stable Firestore document ID from a topic name."""
    slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")
    return slug or "unknown-topic"


def load_trust_scores(path: Path = DEFAULT_TRUST_SCORES_PATH) -> TrustScoresArtifact:
    """Load the pipeline trust score artifact."""
    if not path.exists():
        raise FirestoreWriterError(f"Trust scores file not found: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    return TrustScoresArtifact.model_validate(payload)


def _topic_payload(topic: Any, *, formula_version: str, written_at: datetime) -> dict[str, Any]:
    return {
        "topic": topic.topic,
        "current_score": topic.current_score,
        "history": [entry.model_dump(mode="json") for entry in topic.history],
        "formula_version": formula_version,
        "updated_at": written_at.isoformat(),
    }


def build_corpus_health(
    artifact: TrustScoresArtifact,
    *,
    staleness_threshold: float = DEFAULT_STALENESS_THRESHOLD,
    run_timestamp: datetime | None = None,
) -> CorpusHealthSummary:
    """Compute aggregate corpus health stats from a trust score artifact."""
    current_scores = [topic.current_score for topic in artifact.topics]
    average_trust_score = round(
        sum(current_scores) / len(current_scores) if current_scores else 0.0,
        2,
    )

    superseded_above_threshold_count = 0
    superseded_count = 0
    recommendation_count = 0
    age_months: list[float] = []
    for topic in artifact.topics:
        for entry in topic.history:
            recommendation_count += 1
            if entry.components.is_superseded:
                superseded_count += 1
            if (
                entry.components.is_superseded
                and entry.trust_score >= staleness_threshold
            ):
                superseded_above_threshold_count += 1
            if entry.is_current:
                age_months.append(entry.components.months_since_publication)

    average_age = (
        round(sum(age_months) / len(age_months), 1) if age_months else 0.0
    )

    return CorpusHealthSummary(
        average_trust_score=average_trust_score,
        superseded_above_threshold_count=superseded_above_threshold_count,
        superseded_count=superseded_count,
        average_guideline_age_months=average_age,
        staleness_threshold=staleness_threshold,
        topic_count=artifact.topic_count,
        recommendation_count=recommendation_count,
        run_timestamp=run_timestamp or datetime.now(UTC),
        source_generated_at=artifact.generated_at,
        formula_version=artifact.formula_version,
    )


def _history_document_id(run_timestamp: datetime) -> str:
    return run_timestamp.astimezone(UTC).strftime("%Y-%m-%d")


def _history_payload(health: CorpusHealthSummary) -> dict[str, Any]:
    return {
        "date": _history_document_id(health.run_timestamp),
        "average_trust_score": health.average_trust_score,
        "topic_count": health.topic_count,
        "recommendation_count": health.recommendation_count,
        "superseded_count": health.superseded_count,
        "average_guideline_age_months": health.average_guideline_age_months,
        "run_timestamp": health.run_timestamp.isoformat(),
        "formula_version": health.formula_version,
    }


def load_previous_topic_state(
    artifact: TrustScoresArtifact,
    *,
    db: firestore.Client,
) -> dict[str, dict[str, Any]]:
    """Read the last published recommendation docs before this run overwrites them."""
    previous: dict[str, dict[str, Any]] = {}
    for topic in artifact.topics:
        doc_id = topic_document_id(topic.topic)
        snap = db.collection(RECOMMENDATIONS_COLLECTION).document(doc_id).get()
        if not snap.exists:
            continue
        data = snap.to_dict() or {}
        history = data.get("history", [])
        previous[topic.topic] = {
            "current_score": float(data.get("current_score", 0.0)),
            "status": derive_topic_status_from_history(history),
        }
    return previous


def write_changelog_events(
    events: list[ChangelogEvent],
    *,
    db: firestore.Client,
) -> int:
    """Append changelog events and prune to the most recent entries."""
    if not events:
        return 0

    batch = db.batch()
    collection = db.collection(CHANGELOG_COLLECTION)
    for event in events:
        ref = collection.document()
        batch.set(ref, event.model_dump(mode="json"))
    batch.commit()

    prune_changelog(db)
    return len(events)


def prune_changelog(
    db: firestore.Client,
    *,
    max_entries: int = CHANGELOG_MAX_ENTRIES,
) -> int:
    """Delete changelog documents beyond the newest max_entries."""
    docs = list(
        db.collection(CHANGELOG_COLLECTION)
        .order_by("timestamp", direction=firestore.Query.DESCENDING)
        .stream()
    )
    stale = docs[max_entries:]
    if not stale:
        return 0

    batch = db.batch()
    for snap in stale:
        batch.delete(snap.reference)
    batch.commit()
    return len(stale)


def write_trust_scores(
    artifact: TrustScoresArtifact,
    *,
    db: firestore.Client | None = None,
    staleness_threshold: float = DEFAULT_STALENESS_THRESHOLD,
) -> WriteSummary:
    """Upsert topic recommendations, corpus health, and changelog events into Firestore."""
    client = db or init_firestore_client()
    written_at = datetime.now(UTC)
    previous_state = load_previous_topic_state(artifact, db=client)
    changelog_events = detect_changelog_events(
        artifact,
        previous_state,
        run_timestamp=written_at,
    )

    batch = client.batch()
    writes = 0

    for topic in artifact.topics:
        doc_id = topic_document_id(topic.topic)
        doc_ref = client.collection(RECOMMENDATIONS_COLLECTION).document(doc_id)
        batch.set(
            doc_ref,
            _topic_payload(topic, formula_version=artifact.formula_version, written_at=written_at),
            merge=True,
        )
        writes += 1

    health = build_corpus_health(
        artifact,
        staleness_threshold=staleness_threshold,
        run_timestamp=written_at,
    )
    health_ref = client.collection(CORPUS_HEALTH_COLLECTION).document(CORPUS_HEALTH_DOCUMENT_ID)
    batch.set(health_ref, health.model_dump(mode="json"), merge=True)
    writes += 1

    history_id = _history_document_id(health.run_timestamp)
    history_ref = health_ref.collection(CORPUS_HEALTH_HISTORY_SUBCOLLECTION).document(history_id)
    batch.set(history_ref, _history_payload(health), merge=True)
    writes += 1

    if writes:
        batch.commit()

    changelog_written = write_changelog_events(changelog_events, db=client)

    raw_project = os.getenv("FIREBASE_PROJECT_ID") or getattr(client, "project", None)
    project_id = raw_project if isinstance(raw_project, str) else None
    return WriteSummary(
        recommendations_written=len(artifact.topics),
        corpus_health_document_id=CORPUS_HEALTH_DOCUMENT_ID,
        trust_scores_path=str(DEFAULT_TRUST_SCORES_PATH),
        changelog_events_written=changelog_written,
        project_id=project_id,
    )


def publish_trust_scores(
    trust_scores_path: Path = DEFAULT_TRUST_SCORES_PATH,
    *,
    staleness_threshold: float | None = None,
) -> WriteSummary:
    """Load trust_scores.json and publish to Firestore."""
    artifact = load_trust_scores(trust_scores_path)
    threshold = (
        staleness_threshold
        if staleness_threshold is not None
        else float(os.getenv("TRUST_STALENESS_THRESHOLD", str(DEFAULT_STALENESS_THRESHOLD)))
    )
    summary = write_trust_scores(artifact, staleness_threshold=threshold)
    summary.trust_scores_path = str(trust_scores_path)
    return summary


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    summary = publish_trust_scores()
    print("Firestore publish complete")
    print(f"  Project: {summary.project_id or '(from service account)'}")
    print(f"  Recommendations upserted: {summary.recommendations_written}")
    print(f"  Changelog events written: {summary.changelog_events_written}")
    print(f"  Corpus health document: {CORPUS_HEALTH_COLLECTION}/{summary.corpus_health_document_id}")
    print(f"  Source: {summary.trust_scores_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
