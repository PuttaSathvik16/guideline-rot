"""Client for the USPSTF Prevention TaskForce recommendations API.

Official references:
- https://www.uspreventiveservicestaskforce.org/apps/api.jsp
- https://www.uspreventiveservicestaskforce.org/files/preventiontaskforce_data_api_wi.pdf

Auth and endpoint notes (verified July 2026):
- Access requires an approved token key from uspstfpda@ahrq.gov (required since March 2021).
- JSON endpoint: https://www.uspreventiveservicestaskforce.org/apps/api
- The issued key is passed as a query parameter. AHRQ documentation refers to this as an
  "access key"; the default parameter name is `accessKey` and can be overridden via
  USPSTF_API_KEY_PARAM if your issued instructions differ.
- The API returns the *current* recommendation set only. It does not expose archived
  statement history or explicit supersession links. Historical version chains are loaded
  from ingestion/archived_seed.json as a documented fallback.
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import UTC, date, datetime
from html import unescape
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv
from pydantic import ValidationError

from ingestion.models import NormalizedRecommendation

logger = logging.getLogger(__name__)

DEFAULT_API_URL = "https://www.uspreventiveservicestaskforce.org/apps/api"
DEFAULT_API_KEY_ENV = "USPSTF_API_KEY"
DEFAULT_API_KEY_PARAM = "accessKey"
ARCHIVED_SEED_PATH = Path(__file__).resolve().parent / "archived_seed.json"
RAW_OUTPUT_PATH = Path(__file__).resolve().parent / "data" / "raw_recommendations.json"
VALID_GRADES = {"A", "B", "C", "D", "I"}
_HTML_TAG_RE = re.compile(r"<[^>]+>")


class USPSTFApiError(RuntimeError):
    """Raised when the Prevention TaskForce API cannot be queried successfully."""


def _strip_html(value: str) -> str:
    """Convert API HTML snippets to plain text while preserving USPSTF wording."""
    text = unescape(value or "")
    text = _HTML_TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def _parse_topic_year(value: str | None) -> date | None:
    if not value:
        return None
    match = re.search(r"(20\d{2}|19\d{2})", value)
    if not match:
        return None
    return date(int(match.group(1)), 1, 1)


def _format_population(sex: str | None, age_range: list[Any] | None) -> str:
    sex_label = (sex or "persons").strip()
    if not age_range or len(age_range) < 2:
        return sex_label
    start, end = age_range[0], age_range[1]
    if start is not None and end is not None:
        return f"{sex_label.title()} aged {start} to {end} years"
    if start is not None:
        return f"{sex_label.title()} aged {start} years or older"
    return sex_label.title()


def _topic_page_url(uspstf_alias: str | None) -> str | None:
    if not uspstf_alias:
        return None
    alias = uspstf_alias.strip().lstrip("/")
    return f"https://www.uspreventiveservicestaskforce.org/uspstf/recommendation/{alias}"


def _grade_text(payload: dict[str, Any], grade: str, grade_ver: int | str | None) -> str:
    grades = payload.get("grades") or {}
    versions = grades.get(grade) or []
    if not versions:
        return ""
    try:
        index = int(grade_ver or 0)
    except (TypeError, ValueError):
        index = 0
    if index < 0 or index >= len(versions):
        index = len(versions) - 1
    return _strip_html(str(versions[index]))


def normalize_api_payload(payload: dict[str, Any]) -> list[NormalizedRecommendation]:
    """Map Prevention TaskForce API JSON into normalized recommendation records."""
    general = payload.get("generalRecommendations") or {}
    records: list[NormalizedRecommendation] = []

    for specific in payload.get("specificRecommendations") or []:
        grade = str(specific.get("grade", "")).upper()
        if grade not in VALID_GRADES:
            continue

        general_key = str(specific.get("general", ""))
        general_info = general.get(general_key, {})
        topic = _strip_html(
            str(general_info.get("topic") or general_info.get("title") or specific.get("title") or "Unknown topic")
        )
        topic_year = str(general_info.get("topicYear") or "").strip() or None
        recommendation_text = _strip_html(str(specific.get("text") or ""))
        if not recommendation_text:
            recommendation_text = _grade_text(payload, grade, specific.get("gradeVer"))

        specific_id = specific.get("id")
        record_id = f"api-{specific_id}" if specific_id is not None else f"api-{topic}-{grade}-{len(records)}"
        age_values = specific.get("ageRange")
        age_tuple: tuple[int | None, int | None] | None = None
        if isinstance(age_values, list) and len(age_values) >= 2:
            age_tuple = (age_values[0], age_values[1])

        records.append(
            NormalizedRecommendation(
                record_id=record_id,
                topic=topic,
                population=_format_population(specific.get("sex"), age_values if isinstance(age_values, list) else None),
                grade=grade,  # type: ignore[arg-type]
                recommendation_text=recommendation_text,
                publication_date=_parse_topic_year(topic_year),
                supersedes_reference=None,
                is_current=True,
                source="api",
                topic_year=topic_year,
                sex=str(specific.get("sex") or "") or None,
                age_range=age_tuple,
                source_url=_topic_page_url(str(general_info.get("uspstfAlias") or "") or None),
                api_specific_id=int(specific_id) if specific_id is not None else None,
            )
        )

    return records


def _api_settings() -> tuple[str, str, str]:
    api_url = os.getenv("USPSTF_API_URL", DEFAULT_API_URL).strip()
    api_key = os.getenv(DEFAULT_API_KEY_ENV, "").strip()
    api_key_param = os.getenv("USPSTF_API_KEY_PARAM", DEFAULT_API_KEY_PARAM).strip() or DEFAULT_API_KEY_PARAM
    return api_url, api_key, api_key_param


def fetch_current_recommendations(
    *,
    session: requests.Session | None = None,
    timeout_seconds: float = 30.0,
) -> list[NormalizedRecommendation]:
    """Pull the current USPSTF recommendation set from the Prevention TaskForce API."""
    api_url, api_key, api_key_param = _api_settings()
    if not api_key:
        raise USPSTFApiError(
            f"{DEFAULT_API_KEY_ENV} is not set. Request a Prevention TaskForce API key from "
            "uspstfpda@ahrq.gov and export it before running ingestion."
        )

    # Per the API instructions, omitting filters returns the broadest result set.
    # We explicitly request all grades and exclude tools-only responses.
    params: list[tuple[str, str]] = [
        (api_key_param, api_key),
        ("tools", "N"),
        ("grade", "A"),
        ("grade", "B"),
        ("grade", "C"),
        ("grade", "D"),
        ("grade", "I"),
    ]

    client = session or requests.Session()
    response = client.get(api_url, params=params, timeout=timeout_seconds)
    if response.status_code in {401, 403}:
        raise USPSTFApiError(
            "Prevention TaskForce API rejected the provided access key "
            f"(HTTP {response.status_code})."
        )
    if response.status_code >= 400:
        raise USPSTFApiError(
            f"Prevention TaskForce API request failed with HTTP {response.status_code}: "
            f"{response.text[:300]}"
        )

    content_type = response.headers.get("Content-Type", "")
    if "json" not in content_type.lower():
        raise USPSTFApiError(
            "Prevention TaskForce API did not return JSON. Verify USPSTF_API_URL and your "
            f"issued key instructions. Content-Type was: {content_type or 'unknown'}"
        )

    payload = response.json()
    records = normalize_api_payload(payload)
    if not records:
        raise USPSTFApiError("Prevention TaskForce API returned zero specificRecommendations.")
    return records


def load_archived_seed(path: Path = ARCHIVED_SEED_PATH) -> list[NormalizedRecommendation]:
    """Load curated historical recommendations because the API lacks version history."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    records: list[NormalizedRecommendation] = []
    for item in raw:
        if isinstance(item.get("publication_date"), str):
            item["publication_date"] = date.fromisoformat(item["publication_date"])
        records.append(NormalizedRecommendation.model_validate(item))
    return records


def _dedupe_records(records: list[NormalizedRecommendation]) -> list[NormalizedRecommendation]:
    seen: set[str] = set()
    unique: list[NormalizedRecommendation] = []
    for record in records:
        if record.record_id in seen:
            continue
        seen.add(record.record_id)
        unique.append(record)
    return unique


def save_raw_recommendations(
    records: list[NormalizedRecommendation],
    output_path: Path = RAW_OUTPUT_PATH,
) -> Path:
    """Persist normalized records for manual inspection."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "record_count": len(records),
        "records": [record.model_dump(mode="json") for record in records],
    }
    output_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return output_path


def run_ingestion(
    *,
    include_archived_seed: bool = True,
    require_api: bool = False,
    output_path: Path = RAW_OUTPUT_PATH,
) -> list[NormalizedRecommendation]:
    """Fetch current API recommendations, merge archived history, and save JSON output."""
    records: list[NormalizedRecommendation] = []

    try:
        api_records = fetch_current_recommendations()
        records.extend(api_records)
        logger.info("Loaded %s current recommendations from the Prevention TaskForce API.", len(api_records))
    except (USPSTFApiError, requests.RequestException, json.JSONDecodeError, ValidationError) as exc:
        if require_api:
            raise
        logger.warning("API ingestion unavailable, continuing with archived seed only: %s", exc)

    if include_archived_seed:
        archived_records = load_archived_seed()
        records.extend(archived_records)
        logger.info("Loaded %s archived seed recommendations.", len(archived_records))

    merged = _dedupe_records(records)
    save_raw_recommendations(merged, output_path=output_path)
    return merged


def main() -> int:
    """CLI entry point for manual ingestion testing."""
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    records = run_ingestion()
    api_count = sum(1 for record in records if record.source == "api")
    archived_count = sum(1 for record in records if record.source == "archived_seed")

    print(f"Ingestion complete: {len(records)} total records")
    print(f"  API records: {api_count}")
    print(f"  Archived seed records: {archived_count}")
    print(f"  Saved to: {RAW_OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
