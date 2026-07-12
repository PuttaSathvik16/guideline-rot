"""Firestore package — write trust scores to Firebase (Spark plan)."""

from firestore.writer import publish_trust_scores, write_trust_scores

__all__ = ["publish_trust_scores", "write_trust_scores"]
