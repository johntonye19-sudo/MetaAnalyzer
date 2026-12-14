# MetaAnalyzer development plan

## Architecture decision

- FastAPI provides the HTTP and OpenAPI API boundary.
- SQLAlchemy 2.x is used with async PostgreSQL.
- PostgreSQL is the production database; SQLite is supported by later offline configuration.
- Celery and Redis provide asynchronous evidence processing.
- React/Vite/TypeScript provides the responsive investigation interface.
- Original evidence will be written to immutable storage and never overwritten.

## Phase 1 scope

Implemented incrementally:

- Repository structure
- Application configuration
- Health and readiness endpoints
- Database base and initial migration
- Authentication foundations
- Docker Compose topology
- Backend and frontend test harnesses

## Evidence intake direction

The evidence workflow borrows high-level architectural ideas from
[Autopsy](https://github.com/sleuthkit/autopsy)'s case/evidence organization and
[Timesketch](https://github.com/google/timesketch)'s staged ingestion and analysis
workflow. No upstream source code is copied.

The current intake slice stores each uploaded original under a generated storage
key, records its SHA-256 digest, size, media type, uploader, and received
timestamp, and scopes access to investigation members. A Celery worker runs
ExifTool against the original and stores extracted metadata separately. Original
downloads are served only after a SHA-256 integrity check. The worker runs
without Linux capabilities, with a read-only root filesystem and read-only
evidence storage. Uploads, analysis transitions, and verified download requests
are recorded in an append-only, per-investigation SHA-256 event chain with an
API integrity check. A database-only hash chain cannot detect removal of its
final events or a full rewrite by a privileged database actor unless its current
tip is anchored externally; signed or remote audit checkpoints remain future
work.

## Commands

```bash
cp .env.example .env
docker compose up --build
```
