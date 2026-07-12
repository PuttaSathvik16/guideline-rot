"""Firebase Admin SDK initialization (delegates to firestore.writer)."""

from firestore.writer import init_firestore_client

__all__ = ["init_firestore_client"]
