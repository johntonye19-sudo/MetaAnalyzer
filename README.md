# MetaAnalyzer

MetaAnalyzer is an intelligent metadata extraction, analysis, and digital forensics platform.

> Status: Phase 1 foundation in progress.

## Quick start

```bash
cp .env.example .env
docker compose up --build
```

- Frontend: http://localhost:5173
- API: http://localhost:8000
- API documentation: http://localhost:8000/docs
- Health: http://localhost:8000/api/health

The initial workspace supports account registration, sign-in, investigation
creation, and member-scoped evidence intake. Uploaded evidence is stored under a
generated key with a SHA-256 integrity record, analyzed asynchronously with
ExifTool, and integrity-checked before download. Evidence lifecycle events are
recorded in a verifiable per-investigation audit chain.

## Development

See [DEVELOPMENT.md](DEVELOPMENT.md) for architecture and implementation progress.
