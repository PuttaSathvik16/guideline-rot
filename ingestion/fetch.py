"""HTTP fetching with local disk cache for reproducible ingestion runs.

TODO:
- fetch_page(url, cache_dir, use_cache, max_retries) -> str
- Respectful User-Agent identifying this as a portfolio research project
- Write-through cache under data/generated/cache/
- Raise FetchError when a USPSTF page cannot be retrieved after retries

Uses `requests` (not Vertex AI or any paid service).
"""
