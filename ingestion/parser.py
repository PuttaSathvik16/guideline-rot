"""Parse authoritative USPSTF recommendation statement HTML pages.

TODO:
- parse_statement_html(html, topic_id, version_id, ...) -> StatementVersion
- Extract title, effective date, recommendation-summary table rows
- Detect supersession banner ("out of date" / "replaced by" links)
- Preserve USPSTF recommendation wording verbatim
- Fail loudly (ParseError) when required page structure is missing
"""
