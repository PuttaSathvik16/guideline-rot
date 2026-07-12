"""Tests for the USPSTF Prevention TaskForce ingestion client."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from ingestion.uspstf_client import (
    USPSTFApiError,
    fetch_current_recommendations,
    load_archived_seed,
    normalize_api_payload,
    run_ingestion,
    save_raw_recommendations,
)

SAMPLE_API_PAYLOAD = {
    "specificRecommendations": [
        {
            "id": 101,
            "title": "Colorectal Cancer Screening",
            "grade": "A",
            "gradeVer": 1,
            "sex": "male",
            "ageRange": [45, 75],
            "text": "<p>The USPSTF recommends screening for colorectal cancer.</p>",
            "general": "9",
        }
    ],
    "grades": {
        "A": [
            "Older grade A wording.",
            "The USPSTF recommends the service. There is high certainty that the net benefit is substantial.",
        ]
    },
    "generalRecommendations": {
        "9": {
            "topic": "Colorectal Cancer Screening",
            "topicYear": "2021",
            "uspstfAlias": "colorectal-cancer-screening",
            "title": "Colorectal Cancer Screening",
        }
    },
}


def test_normalize_api_payload_maps_required_fields():
    records = normalize_api_payload(SAMPLE_API_PAYLOAD)
    assert len(records) == 1
    record = records[0]
    assert record.topic == "Colorectal Cancer Screening"
    assert record.grade == "A"
    assert "colorectal cancer" in record.recommendation_text.lower()
    assert record.population == "Male aged 45 to 75 years"
    assert record.publication_date == date(2021, 1, 1)
    assert record.is_current is True
    assert record.supersedes_reference is None
    assert record.source == "api"
    assert record.source_url.endswith("/colorectal-cancer-screening")


def test_load_archived_seed_includes_supersession_links():
    records = load_archived_seed()
    assert len(records) >= 10
    updated = next(
        record for record in records if record.record_id == "archived-colorectal-2021-45-75"
    )
    assert updated.supersedes_reference == "archived-colorectal-2016-50-75"
    assert updated.is_current is True


def test_fetch_current_recommendations_requires_api_key(monkeypatch):
    monkeypatch.delenv("USPSTF_API_KEY", raising=False)
    with pytest.raises(USPSTFApiError, match="USPSTF_API_KEY is not set"):
        fetch_current_recommendations()


def test_fetch_current_recommendations_uses_env_key(monkeypatch):
    monkeypatch.setenv("USPSTF_API_KEY", "demo-key")
    monkeypatch.setenv("USPSTF_API_KEY_PARAM", "accessKey")

    class FakeResponse:
        status_code = 200
        headers = {"Content-Type": "application/json"}
        text = json.dumps(SAMPLE_API_PAYLOAD)

        @staticmethod
        def json():
            return SAMPLE_API_PAYLOAD

    class FakeSession:
        def get(self, url, params=None, timeout=None):
            assert url.endswith("/apps/api")
            assert ("accessKey", "demo-key") in params
            assert ("tools", "N") in params
            return FakeResponse()

    records = fetch_current_recommendations(session=FakeSession())
    assert len(records) == 1
    assert records[0].record_id == "api-101"


def test_run_ingestion_falls_back_to_archived_seed_without_api_key(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("USPSTF_API_KEY", raising=False)
    output_path = tmp_path / "raw_recommendations.json"

    records = run_ingestion(include_archived_seed=True, output_path=output_path)

    assert records
    assert all(record.source == "archived_seed" for record in records)
    assert output_path.exists()
    payload = json.loads(output_path.read_text(encoding="utf-8"))
    assert payload["record_count"] == len(records)


def test_save_raw_recommendations_writes_json(tmp_path: Path):
    records = load_archived_seed()[:2]
    output_path = tmp_path / "raw.json"
    save_raw_recommendations(records, output_path=output_path)
    saved = json.loads(output_path.read_text(encoding="utf-8"))
    assert saved["record_count"] == 2
    assert len(saved["records"]) == 2
