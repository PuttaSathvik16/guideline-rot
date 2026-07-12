"""Deterministic Trust Decay Score computation.

TODO:
- compute_trust_decay_score(...) -> TrustDecayScore (0-100)
- Component breakdown (persist all parts for dashboard explainability):
    base_superseded:  50 pts — guidance is no longer current
    time_decay:       up to 20 pts — years since replacement
    grade_change:     up to 20 pts — grade delta severity / direction reversal
    semantic_divergence: up to 10 pts — recommendation text drift
- Current guidance always scores 0
- No LLM involvement in scoring
"""
