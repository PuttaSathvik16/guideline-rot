# Implementation notes

Placeholder for design decisions and open questions.

## Data source

- Public USPSTF HTML pages (current + archived), not the approval-only Prevention TaskForce API
- Prototype scope: breast, colorectal, and prostate cancer screening version chains

## Trust Decay Score (draft)

- Current guidance: 0
- Superseded: 50 base + up to 20 time + up to 20 grade change + up to 10 semantic drift
- Deterministic and explainable - no LLM scoring

## Secrets

| Key | Where used |
| --- | --- |
| `GEMINI_API_KEY` | Pipeline embeddings (GitHub Actions) |
| `VITE_GEMINI_API_KEY` | Browser Q&A demo (referrer-restricted, separate key) |
| `FIREBASE_SERVICE_ACCOUNT_JSON` | Admin SDK writes from GitHub Actions only |

## Open items

- [ ] Add `data/topics.yaml` manifest
- [ ] Add `firestore.rules` (public read, no browser write)
- [ ] Add `firebase.json` for Hosting deploy
- [ ] Fill in README setup instructions
