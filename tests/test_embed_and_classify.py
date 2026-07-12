"""Tests for pipeline/embed_and_classify.py."""

from __future__ import annotations

import json
from pathlib import Path

from ingestion.models import NormalizedRecommendation
from pipeline.embed_and_classify import (
    ClassifiedPairsArtifact,
    EmbeddedRecommendation,
    PairClassification,
    PipelineConfig,
    classify_pair,
    embed_records,
    find_candidate_pairs,
    load_normalized_records,
    run_embed_and_classify,
    save_classified_pairs,
)


def _record(
    record_id: str,
    *,
    topic: str,
    population: str,
    text: str,
    grade: str = "A",
    is_current: bool = False,
) -> NormalizedRecommendation:
    return NormalizedRecommendation(
        record_id=record_id,
        topic=topic,
        population=population,
        grade=grade,  # type: ignore[arg-type]
        recommendation_text=text,
        is_current=is_current,
        source="archived_seed",
    )


class FakeModels:
    def __init__(self, embed_values: list[float], classification: PairClassification):
        self.embed_values = embed_values
        self.classification = classification
        self.embed_calls = 0
        self.generate_calls = 0

    def embed_content(self, *, model, contents, config=None):
        self.embed_calls += 1
        return type(
            "EmbedResponse",
            (),
            {"embeddings": [type("Embedding", (), {"values": self.embed_values})()]},
        )()

    def generate_content(self, *, model, contents, config=None):
        self.generate_calls += 1
        return type("GenerateResponse", (), {"text": self.classification.model_dump_json()})()


class FakeClient:
    def __init__(self, models: FakeModels):
        self.models = models


def test_load_normalized_records_reads_ingestion_output():
    records = load_normalized_records()
    assert len(records) >= 10
    assert all(isinstance(record, NormalizedRecommendation) for record in records)


def test_find_candidate_pairs_within_topic():
    records = [
        EmbeddedRecommendation(
            **_record("current", topic="Colorectal", population="Adults 45-75", text="Start at 45", is_current=True).model_dump(),
            embedding=[1.0, 0.0],
        ),
        EmbeddedRecommendation(
            **_record("prior", topic="Colorectal", population="Adults 50-75", text="Start at 50").model_dump(),
            embedding=[0.9, 0.1],
        ),
        EmbeddedRecommendation(
            **_record("other-topic", topic="Breast", population="Women 40-74", text="Mammography", is_current=True).model_dump(),
            embedding=[0.0, 1.0],
        ),
    ]
    pairs = find_candidate_pairs(records, similarity_threshold=0.5)
    assert len(pairs) == 1
    assert pairs[0].current_record_id == "current"
    assert pairs[0].prior_record_id == "prior"


def test_embed_and_classify_pair_with_structured_output(monkeypatch):
    config = PipelineConfig(
        api_key="test-key",
        request_delay_seconds=0,
        max_pairs_to_classify=5,
        similarity_threshold=0.1,
    )
    fake_models = FakeModels(
        embed_values=[1.0, 0.0, 0.0],
        classification=PairClassification(
            relationship="SUPERSEDES",
            justification="The current guidance lowers the starting age from 50 to 45.",
        ),
    )
    client = FakeClient(fake_models)

    records = [
        _record("c1", topic="Colorectal", population="Adults 45-75", text="Start at 45", is_current=True),
        _record("p1", topic="Colorectal", population="Adults 50-75", text="Start at 50"),
    ]
    embedded = embed_records(records, client=client, config=config)
    pairs = find_candidate_pairs(embedded, similarity_threshold=0.1, max_pairs=5)
    assert pairs

    classified = classify_pair(pairs[0], client=client, config=config)
    assert classified.relationship == "SUPERSEDES"
    assert classified.justification


def test_run_embed_and_classify_writes_artifact(tmp_path: Path, monkeypatch):
    input_path = tmp_path / "raw.json"
    output_path = tmp_path / "classified_pairs.json"
    records = load_normalized_records()
    input_path.write_text(
        json.dumps({"records": [record.model_dump(mode="json") for record in records[:4]]}),
        encoding="utf-8",
    )

    config = PipelineConfig(
        api_key="test-key",
        input_path=input_path,
        output_path=output_path,
        request_delay_seconds=0,
        max_pairs_to_classify=2,
        similarity_threshold=0.1,
    )

    fake_models = FakeModels(
        embed_values=[1.0, 0.2, 0.1],
        classification=PairClassification(
            relationship="REAFFIRMS",
            justification="Both statements recommend screening for overlapping adult populations.",
        ),
    )

    monkeypatch.setattr(
        "pipeline.embed_and_classify.genai.Client",
        lambda api_key: FakeClient(fake_models),
    )

    artifact = run_embed_and_classify(config)
    assert isinstance(artifact, ClassifiedPairsArtifact)
    assert artifact.pair_count <= 2
    assert output_path.exists()
    saved = json.loads(output_path.read_text(encoding="utf-8"))
    assert "classification_counts" in saved
    assert "pairs" in saved


def test_save_classified_pairs_round_trip(tmp_path: Path):
    from datetime import UTC, datetime

    from pipeline.embed_and_classify import ClassifiedPair

    artifact = ClassifiedPairsArtifact(
        generated_at=datetime.now(UTC),
        embedding_model="gemini-embedding-2",
        chat_model="gemini-2.5-flash-lite",
        input_path="input.json",
        similarity_threshold=0.55,
        pair_count=1,
        classification_counts={"SUPERSEDES": 1},
        pairs=[
            ClassifiedPair(
                topic="Demo",
                current_record_id="c",
                prior_record_id="p",
                cosine_similarity=0.9,
                current_population="A",
                prior_population="B",
                current_grade="A",
                prior_grade="B",
                current_text="Current",
                prior_text="Prior",
                relationship="SUPERSEDES",
                justification="Updated guidance.",
                classified_at=datetime.now(UTC),
            )
        ],
    )

    out = tmp_path / "out.json"
    save_classified_pairs(artifact, output_path=out)
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["pair_count"] == 1
