"""Ingestion orchestrator — fetch and parse all manifest entries.

TODO:
- ingest_manifest(manifest, cache_dir, html_overrides) -> list[StatementVersion]
- Support html_overrides for offline/fixture-based testing
- CLI entry point: python -m ingestion.run [--manifest PATH] [--no-cache]
"""
