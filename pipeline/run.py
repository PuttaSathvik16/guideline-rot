"""Pipeline orchestrator — embeddings, contradiction detection, scoring, export.

TODO:
- run_pipeline(dry_run=True, use_live_embeddings=False) -> PipelineArtifacts
- Call ingestion.ingest_manifest() to get statement versions
- Build GuidanceChunk records with embeddings + trust_decay_score
- Write reproducible JSON to data/generated/ (dry-run is default)
- Optional --publish flag delegates to firestore.publisher
"""
