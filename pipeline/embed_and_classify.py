"""Embedding + LLM classification of USPSTF recommendation pairs.

Uses the Google AI Studio Gemini API via google-genai:
- Embeddings: gemini-embedding-2 (stable, per ai.google.dev/gemini-api/docs/embeddings)
- Classification judge: gemini-2.5-flash-lite (budget chat model, per ai.google.dev/gemini-api/docs/models)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from ingestion.models import NormalizedRecommendation

logger = logging.getLogger(__name__)

DEFAULT_INPUT_PATH = (
    Path(__file__).resolve().parent.parent / "ingestion" / "data" / "raw_recommendations.json"
)
DEFAULT_OUTPUT_PATH = Path(__file__).resolve().parent / "data" / "classified_pairs.json"

DEFAULT_EMBEDDING_MODEL = "gemini-embedding-2"
DEFAULT_CHAT_MODEL = "gemini-2.5-flash-lite"
DEFAULT_EMBEDDING_DIMENSIONS = 768

RelationshipLabel = Literal["SUPERSEDES", "REAFFIRMS", "CONTRADICTS", "UNRELATED"]


class EmbeddedRecommendation(NormalizedRecommendation):
    """Normalized recommendation enriched with an embedding vector."""

    embedding: list[float] = Field(default_factory=list)


class PairClassification(BaseModel):
    """Structured LLM judge output for one recommendation pair."""

    relationship: RelationshipLabel
    justification: str = Field(
        ...,
        min_length=1,
        description="One-sentence explanation of the classification.",
    )


class CandidatePair(BaseModel):
    topic: str
    current_record_id: str
    prior_record_id: str
    cosine_similarity: float
    current_population: str
    prior_population: str
    current_grade: str
    prior_grade: str
    current_text: str
    prior_text: str


class ClassifiedPair(CandidatePair):
    relationship: RelationshipLabel
    justification: str
    classified_at: datetime


class ClassifiedPairsArtifact(BaseModel):
    generated_at: datetime
    embedding_model: str
    chat_model: str
    input_path: str
    similarity_threshold: float
    pair_count: int
    classification_counts: dict[str, int]
    pairs: list[ClassifiedPair]


class PipelineConfig(BaseModel):
    api_key: str
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    chat_model: str = DEFAULT_CHAT_MODEL
    embedding_dimensions: int = DEFAULT_EMBEDDING_DIMENSIONS
    request_delay_seconds: float = 1.0
    max_pairs_to_classify: int = 20
    similarity_threshold: float = 0.55
    input_path: Path = DEFAULT_INPUT_PATH
    output_path: Path = DEFAULT_OUTPUT_PATH


class PipelineError(RuntimeError):
    """Raised when embed/classify cannot complete."""


def load_config() -> PipelineConfig:
    """Load pipeline settings from environment variables."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise PipelineError(
            "GEMINI_API_KEY is not set. Create one in Google AI Studio and export it before running."
        )
    return PipelineConfig(
        api_key=api_key,
        embedding_model=os.getenv("GEMINI_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL).strip(),
        chat_model=os.getenv("GEMINI_CHAT_MODEL", DEFAULT_CHAT_MODEL).strip(),
        embedding_dimensions=int(os.getenv("GEMINI_EMBEDDING_DIMENSIONS", str(DEFAULT_EMBEDDING_DIMENSIONS))),
        request_delay_seconds=float(os.getenv("PIPELINE_REQUEST_DELAY_SECONDS", "1.0")),
        max_pairs_to_classify=int(os.getenv("PIPELINE_MAX_PAIRS_TO_CLASSIFY", "20")),
        similarity_threshold=float(os.getenv("PIPELINE_SIMILARITY_THRESHOLD", "0.55")),
        input_path=Path(os.getenv("PIPELINE_INPUT_PATH", str(DEFAULT_INPUT_PATH))),
        output_path=Path(os.getenv("PIPELINE_OUTPUT_PATH", str(DEFAULT_OUTPUT_PATH))),
    )


def load_normalized_records(path: Path = DEFAULT_INPUT_PATH) -> list[NormalizedRecommendation]:
    """Load normalized recommendations produced by ingestion."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    records = payload.get("records", payload)
    return [NormalizedRecommendation.model_validate(item) for item in records]


def _embedding_input(record: NormalizedRecommendation) -> str:
    return (
        f"Topic: {record.topic}\n"
        f"Population: {record.population}\n"
        f"Grade: {record.grade}\n"
        f"Recommendation: {record.recommendation_text}"
    )


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = sum(a * a for a in left) ** 0.5
    right_norm = sum(b * b for b in right) ** 0.5
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def embed_records(
    records: list[NormalizedRecommendation],
    *,
    client: genai.Client,
    config: PipelineConfig,
) -> list[EmbeddedRecommendation]:
    """Generate one embedding per recommendation using Gemini Embedding 2."""
    embedded: list[EmbeddedRecommendation] = []
    for index, record in enumerate(records):
        response = client.models.embed_content(
            model=config.embedding_model,
            contents=_embedding_input(record),
            config=types.EmbedContentConfig(output_dimensionality=config.embedding_dimensions),
        )
        vector = list(response.embeddings[0].values)
        embedded.append(EmbeddedRecommendation(**record.model_dump(), embedding=vector))
        if index < len(records) - 1 and config.request_delay_seconds > 0:
            time.sleep(config.request_delay_seconds)
    return embedded


def find_reference_pairs(
    records: list[NormalizedRecommendation],
) -> list[CandidatePair]:
    """Build candidate pairs from explicit supersedes_reference links in ingestion."""
    by_id = {record.record_id: record for record in records}
    pairs: list[CandidatePair] = []

    for current in records:
        prior_id = current.supersedes_reference
        if not prior_id or prior_id not in by_id:
            continue
        prior = by_id[prior_id]
        pairs.append(
            CandidatePair(
                topic=current.topic,
                current_record_id=current.record_id,
                prior_record_id=prior.record_id,
                cosine_similarity=1.0,
                current_population=current.population,
                prior_population=prior.population,
                current_grade=current.grade,
                prior_grade=prior.grade,
                current_text=current.recommendation_text,
                prior_text=prior.recommendation_text,
            )
        )

    return pairs


def _pair_key(pair: CandidatePair) -> tuple[str, str]:
    return pair.current_record_id, pair.prior_record_id


def merge_candidate_pairs(
    reference_pairs: list[CandidatePair],
    similarity_pairs: list[CandidatePair],
) -> list[CandidatePair]:
    """Prefer explicit reference-linked pairs; dedupe by current/prior IDs."""
    merged: dict[tuple[str, str], CandidatePair] = {}
    for pair in similarity_pairs:
        merged[_pair_key(pair)] = pair
    for pair in reference_pairs:
        merged[_pair_key(pair)] = pair
    return list(merged.values())


def find_candidate_pairs(
    records: list[EmbeddedRecommendation],
    *,
    similarity_threshold: float,
    max_pairs: int | None = None,
) -> list[CandidatePair]:
    """Compare current vs prior records within each topic using cosine similarity."""
    by_topic: dict[str, list[EmbeddedRecommendation]] = {}
    for record in records:
        by_topic.setdefault(record.topic, []).append(record)

    candidates: list[CandidatePair] = []
    for topic, topic_records in by_topic.items():
        current_records = [record for record in topic_records if record.is_current]
        prior_records = [record for record in topic_records if not record.is_current]
        if not current_records or not prior_records:
            continue

        for current in current_records:
            for prior in prior_records:
                similarity = cosine_similarity(current.embedding, prior.embedding)
                if similarity < similarity_threshold:
                    continue
                candidates.append(
                    CandidatePair(
                        topic=topic,
                        current_record_id=current.record_id,
                        prior_record_id=prior.record_id,
                        cosine_similarity=round(similarity, 4),
                        current_population=current.population,
                        prior_population=prior.population,
                        current_grade=current.grade,
                        prior_grade=prior.grade,
                        current_text=current.recommendation_text,
                        prior_text=prior.recommendation_text,
                    )
                )

    candidates.sort(key=lambda pair: pair.cosine_similarity, reverse=True)
    if max_pairs is not None:
        return candidates[:max_pairs]
    return candidates


def _judge_prompt(pair: CandidatePair) -> str:
    return f"""
You are reviewing U.S. Preventive Services Task Force (USPSTF) clinical guidance.

Compare the CURRENT recommendation to the PRIOR recommendation and classify their relationship.

Definitions:
- SUPERSEDES: the current recommendation replaces or materially updates the prior guidance.
  Use SUPERSEDES when screening ages/thresholds change (e.g. start age 50 -> 45),
  population criteria change, or the grade letter changes in a way that updates clinical direction.
- REAFFIRMS: the current recommendation largely agrees with the prior guidance for the same clinical question
  with no material change to who should be screened or what grade applies.
- CONTRADICTS: the current recommendation conflicts with or reverses the prior guidance.
- UNRELATED: the texts address different populations or clinical questions despite the same topic label.

Important: a lowered screening start age, narrowed/broadened population, or grade change (e.g. D -> C)
is SUPERSEDES, not REAFFIRMS, even when both statements recommend screening.

Return JSON only with:
- relationship: one of SUPERSEDES, REAFFIRMS, CONTRADICTS, UNRELATED
- justification: one sentence explaining why

Topic: {pair.topic}

PRIOR ({pair.prior_grade}) population: {pair.prior_population}
PRIOR text: {pair.prior_text}

CURRENT ({pair.current_grade}) population: {pair.current_population}
CURRENT text: {pair.current_text}
""".strip()


def classify_pair(
    pair: CandidatePair,
    *,
    client: genai.Client,
    config: PipelineConfig,
    log_raw: bool = False,
) -> PairClassification:
    """Use Gemini structured output to classify one candidate pair."""
    response = client.models.generate_content(
        model=config.chat_model,
        contents=_judge_prompt(pair),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=PairClassification,
            temperature=0.0,
        ),
    )
    raw = response.text
    if log_raw:
        logger.info(
            "RAW GEMINI JUDGE RESPONSE for %s -> %s: %s",
            pair.prior_record_id,
            pair.current_record_id,
            raw,
        )
    if not raw:
        raise PipelineError(f"Classifier returned empty output for pair {pair.current_record_id}->{pair.prior_record_id}")
    return PairClassification.model_validate_json(raw)


def classify_reference_pair(pair: CandidatePair) -> ClassifiedPair:
    """Deterministic SUPERSEDES label for ingestion supersedes_reference links."""
    grade_note = (
        f" Grade changed {pair.prior_grade} -> {pair.current_grade}."
        if pair.prior_grade != pair.current_grade
        else ""
    )
    population_note = (
        " Population criteria updated."
        if pair.prior_population != pair.current_population
        else ""
    )
    return ClassifiedPair(
        **pair.model_dump(),
        relationship="SUPERSEDES",
        justification=(
            "Current guidance explicitly replaces the prior version per ingestion lineage."
            f"{grade_note}{population_note}"
        ).strip(),
        classified_at=datetime.now(UTC),
    )


def classify_pairs(
    pairs: list[CandidatePair],
    *,
    client: genai.Client,
    config: PipelineConfig,
    reference_pair_keys: set[tuple[str, str]] | None = None,
    judge_all: bool = False,
    log_raw_first: bool = False,
) -> list[ClassifiedPair]:
    """Classify each candidate pair with rate limiting between judge calls."""
    reference_pair_keys = reference_pair_keys or set()
    classified: list[ClassifiedPair] = []
    logged_raw = False
    for index, pair in enumerate(pairs):
        use_reference_stub = (
            not judge_all and _pair_key(pair) in reference_pair_keys
        )
        if use_reference_stub:
            classified.append(classify_reference_pair(pair))
        else:
            result = classify_pair(
                pair,
                client=client,
                config=config,
                log_raw=log_raw_first and not logged_raw,
            )
            logged_raw = logged_raw or log_raw_first
            classified.append(
                ClassifiedPair(
                    **pair.model_dump(),
                    relationship=result.relationship,
                    justification=result.justification,
                    classified_at=datetime.now(UTC),
                )
            )
        if index < len(pairs) - 1 and config.request_delay_seconds > 0:
            time.sleep(config.request_delay_seconds)
    return classified


def save_classified_pairs(
    artifact: ClassifiedPairsArtifact,
    output_path: Path = DEFAULT_OUTPUT_PATH,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        artifact.model_dump_json(indent=2),
        encoding="utf-8",
    )
    return output_path


def build_reference_classified_artifact(
    records: list[NormalizedRecommendation],
    *,
    input_path: Path = DEFAULT_INPUT_PATH,
) -> ClassifiedPairsArtifact:
    """Build classified_pairs.json from ingestion supersedes_reference links only."""
    reference_pairs = find_reference_pairs(records)
    classified = [classify_reference_pair(pair) for pair in reference_pairs]
    counts = Counter(pair.relationship for pair in classified)
    return ClassifiedPairsArtifact(
        generated_at=datetime.now(UTC),
        embedding_model="reference-only",
        chat_model="reference-only",
        input_path=str(input_path),
        similarity_threshold=1.0,
        pair_count=len(classified),
        classification_counts=dict(sorted(counts.items())),
        pairs=classified,
    )


def run_embed_and_classify(
    config: PipelineConfig | None = None,
    *,
    judge_all: bool = False,
    log_raw_first: bool = False,
) -> ClassifiedPairsArtifact:
    """Embed ingested records, find candidate pairs, classify them, and persist results."""
    cfg = config or load_config()
    records = load_normalized_records(cfg.input_path)
    if not records:
        raise PipelineError(f"No records found in {cfg.input_path}")

    reference_pairs = find_reference_pairs(records)
    reference_keys = {_pair_key(pair) for pair in reference_pairs}

    client = genai.Client(api_key=cfg.api_key)
    embedded = embed_records(records, client=client, config=cfg)
    similarity_candidates = find_candidate_pairs(
        embedded,
        similarity_threshold=cfg.similarity_threshold,
        max_pairs=None,
    )
    candidates = merge_candidate_pairs(reference_pairs, similarity_candidates)
    candidates.sort(
        key=lambda pair: (
            _pair_key(pair) not in reference_keys,
            -pair.cosine_similarity,
        ),
    )
    if cfg.max_pairs_to_classify is not None:
        must_keep = [pair for pair in candidates if _pair_key(pair) in reference_keys]
        optional = [pair for pair in candidates if _pair_key(pair) not in reference_keys]
        remaining = max(0, cfg.max_pairs_to_classify - len(must_keep))
        candidates = must_keep + optional[:remaining]

    classified = (
        classify_pairs(
            candidates,
            client=client,
            config=cfg,
            reference_pair_keys=reference_keys,
            judge_all=judge_all,
            log_raw_first=log_raw_first,
        )
        if candidates
        else []
    )
    counts = Counter(pair.relationship for pair in classified)

    artifact = ClassifiedPairsArtifact(
        generated_at=datetime.now(UTC),
        embedding_model=cfg.embedding_model,
        chat_model=cfg.chat_model,
        input_path=str(cfg.input_path),
        similarity_threshold=cfg.similarity_threshold,
        pair_count=len(classified),
        classification_counts=dict(sorted(counts.items())),
        pairs=classified,
    )
    save_classified_pairs(artifact, output_path=cfg.output_path)
    return artifact


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Embed and classify USPSTF recommendation pairs.")
    parser.add_argument("--input", type=Path, default=None, help="Path to raw_recommendations.json")
    parser.add_argument("--output", type=Path, default=None, help="Path to classified_pairs.json")
    parser.add_argument("--max-pairs", type=int, default=None, help="Maximum pairs to classify")
    parser.add_argument(
        "--similarity-threshold",
        type=float,
        default=None,
        help="Minimum cosine similarity for candidate pairs",
    )
    parser.add_argument(
        "--references-only",
        action="store_true",
        help="Build classified_pairs.json from supersedes_reference links without calling Gemini",
    )
    parser.add_argument(
        "--judge-all",
        action="store_true",
        help="Send every candidate pair to the Gemini judge, including reference-linked pairs",
    )
    parser.add_argument(
        "--log-raw-first",
        action="store_true",
        help="Log the raw JSON response from the first Gemini judge call",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = _build_parser().parse_args(argv)

    if args.references_only:
        input_path = args.input or DEFAULT_INPUT_PATH
        output_path = args.output or DEFAULT_OUTPUT_PATH
        records = load_normalized_records(input_path)
        artifact = build_reference_classified_artifact(records, input_path=input_path)
        save_classified_pairs(artifact, output_path=output_path)
        print(f"Saved {artifact.pair_count} reference-linked pairs to {output_path}")
        print("Classification summary:")
        for label in ["SUPERSEDES", "REAFFIRMS", "CONTRADICTS", "UNRELATED"]:
            print(f"  {label}: {artifact.classification_counts.get(label, 0)}")
        return 0

    config = load_config()
    if args.input:
        config.input_path = args.input
    if args.output:
        config.output_path = args.output
    if args.max_pairs is not None:
        config.max_pairs_to_classify = args.max_pairs
    if args.similarity_threshold is not None:
        config.similarity_threshold = args.similarity_threshold

    artifact = run_embed_and_classify(
        config,
        judge_all=args.judge_all,
        log_raw_first=args.log_raw_first,
    )
    print(f"Saved {artifact.pair_count} classified pairs to {config.output_path}")
    print(f"  embedding_model: {artifact.embedding_model}")
    print(f"  chat_model: {artifact.chat_model}")
    print("Classification summary:")
    for label in ["SUPERSEDES", "REAFFIRMS", "CONTRADICTS", "UNRELATED"]:
        print(f"  {label}: {artifact.classification_counts.get(label, 0)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
