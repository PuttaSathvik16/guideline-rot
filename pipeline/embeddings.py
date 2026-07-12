"""Gemini embedding helpers using the official google-genai SDK.

TODO:
- EmbeddingClient wrapping genai.Client(api_key=...) from GEMINI_API_KEY env var
- embed_text(text) -> (vector, metadata) using gemini-embedding-2 at 768 dims
- Request cap via PIPELINE_MAX_EMBED_REQUESTS to protect free tier
- DeterministicEmbeddingClient stub for offline/tests (no API key required)

Never configure Vertex AI — use Google AI Studio endpoint only.
"""
