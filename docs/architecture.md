# Architecture

> Placeholder - diagram and narrative to be completed during implementation.

## System overview

```mermaid
flowchart LR
    uspstf[USPSTFPages] --> ingestion[ingestion]
    ingestion --> pipeline[pipeline]
    geminiBatch[GeminiEmbeddingAPI] --> pipeline
    pipeline --> artifacts[LocalJSONArtifacts]
    pipeline --> firestorePkg[firestore]
    firestorePkg --> firestoreDb[(FirestoreSpark)]
    firestoreDb --> web[webDashboard]
    firestoreDb --> retrieval[BrowserCosineRetrieval]
    geminiBrowser[GeminiGenerateAndEmbed] --> retrieval
    retrieval --> qa[QandAWithStaleFlags]
    gha[GitHubActions] --> ingestion
    gha --> pipeline
    hosting[FirebaseHosting] --> web
```

## Package responsibilities

| Package | Role |
| --- | --- |
| `ingestion/` | Fetch and parse public USPSTF HTML pages |
| `pipeline/` | Embeddings, contradiction detection, trust decay scoring |
| `firestore/` | Publish scored chunks to Firestore via Admin SDK |
| `web/` | Dashboard + browser-only Q&A demo |

## Constraints

- Zero cost: Firebase Spark + Google AI Studio free tier
- Gemini via `generativelanguage.googleapis.com`, never Vertex AI
- Heavy compute in GitHub Actions only
- No PHI
