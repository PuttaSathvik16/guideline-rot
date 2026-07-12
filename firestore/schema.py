"""Firestore collection and document schema definitions.

TODO:
- Collection names: guidance_chunks, topics, pipeline_runs
- GuidanceChunk document fields (chunk_id, topic_id, version_id, population,
  recommendation, grade, trust_decay_score, embedding, source_url, ...)
- Deterministic document IDs for idempotent upserts
- Keep embedding vectors under Firestore 1 MiB document limit (768 floats OK)
"""
