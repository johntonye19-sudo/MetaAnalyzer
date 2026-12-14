import asyncio
import hashlib
import json
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import app.auth.entities  # noqa: F401
from app.core.celery_app import celery_app
from app.core.config import get_settings
import app.investigations.entities  # noqa: F401
from app.investigations.audit import append_audit_event
from app.investigations.evidence import Evidence

logger = logging.getLogger(__name__)


async def _extract_metadata(evidence_id: int) -> None:
    settings = get_settings()
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as db:
            result = await db.execute(select(Evidence).where(Evidence.id == evidence_id))
            evidence = result.scalar_one_or_none()
            if evidence is None:
                logger.warning("Evidence record %s no longer exists", evidence_id)
                return

            evidence.analysis_status = "processing"
            evidence.analysis_error = None
            await append_audit_event(
                db,
                investigation_id=evidence.investigation_id,
                evidence_id=evidence.id,
                actor_user_id=None,
                event_type="analysis.started",
                event_data={},
            )
            await db.commit()
            storage_root = Path(settings.storage_root).resolve()
            evidence_path = (storage_root / evidence.storage_key).resolve()
            if not evidence_path.is_relative_to(storage_root):
                raise ValueError("Evidence storage key is outside the configured storage root")

        process = await asyncio.create_subprocess_exec(
            "exiftool",
            "-json",
            "-G1",
            "-a",
            "-s",
            "-u",
            str(evidence_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, _ = await asyncio.wait_for(process.communicate(), timeout=120)
        except TimeoutError:
            process.kill()
            await process.communicate()
            raise

        if process.returncode:
            raise RuntimeError(f"ExifTool exited with status {process.returncode}")

        parsed = json.loads(stdout)
        metadata = parsed[0] if parsed else {}
        metadata = {
            key: value
            for key, value in metadata.items()
            if key != "SourceFile" and not key.startswith("System:")
        }
        async with session_factory() as db:
            result = await db.execute(select(Evidence).where(Evidence.id == evidence_id))
            evidence = result.scalar_one_or_none()
            if evidence is None:
                return
            evidence.extracted_metadata = metadata
            evidence.analysis_status = "completed"
            evidence.analysis_error = None
            metadata_digest = hashlib.sha256(
                json.dumps(metadata, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
            ).hexdigest()
            await append_audit_event(
                db,
                investigation_id=evidence.investigation_id,
                evidence_id=evidence.id,
                actor_user_id=None,
                event_type="analysis.completed",
                event_data={"metadata_sha256": metadata_digest, "metadata_fields": len(metadata)},
            )
            await db.commit()
    except Exception:
        logger.exception("Metadata extraction failed for evidence %s", evidence_id)
        async with session_factory() as db:
            result = await db.execute(select(Evidence).where(Evidence.id == evidence_id))
            evidence = result.scalar_one_or_none()
            if evidence is not None:
                evidence.analysis_status = "failed"
                evidence.analysis_error = "Metadata extraction failed"
                await append_audit_event(
                    db,
                    investigation_id=evidence.investigation_id,
                    evidence_id=evidence.id,
                    actor_user_id=None,
                    event_type="analysis.failed",
                    event_data={"reason": "metadata_extraction_failed"},
                )
                await db.commit()
    finally:
        await engine.dispose()


@celery_app.task(name="metaanalyzer.extract_evidence_metadata")
def extract_evidence_metadata(evidence_id: int) -> None:
    asyncio.run(_extract_metadata(evidence_id))
