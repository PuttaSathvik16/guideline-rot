"""Publish pipeline artifacts to Firestore.

TODO:
- publish_artifacts(artifacts: PipelineArtifacts) -> None
- Batched upserts (max ~400 writes per batch)
- Upsert guidance_chunks, topics, and pipeline_runs collections
- Idempotent: re-running the pipeline overwrites same document IDs
"""
