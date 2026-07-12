"""Contradiction and change detection across sequential USPSTF versions.

TODO:
- match_population_rows(old_version, new_version) -> list[PopulationMatch]
  Align rows by normalized population cues + embedding cosine similarity
- build_grade_transitions(matches) -> list[GradeTransition]
  Detect grade changes (A/B/C/D/I) and direction reversals
- detect_supersession(version) from authoritative "replaced by" links
- Explicit unmatched / new_population / removed_population states for audit
"""
