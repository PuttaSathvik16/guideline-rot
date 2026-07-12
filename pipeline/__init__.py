"""Pipeline package — embeddings, contradiction detection, and trust decay scoring.

This package takes parsed StatementVersion records from `ingestion/` and:
- Generates Gemini embeddings for each population-level recommendation chunk
- Detects supersession links and grade changes across version chains
- Computes a deterministic 0-100 Trust Decay Score per chunk
- Exports local JSON artifacts before any Firestore publish

Scoring is rule-based and explainable — an LLM never assigns the score.
"""
