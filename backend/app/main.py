from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.audit import router as audit_router
from app.api.evidence import router as evidence_router
from app.api.health import router as health_router
from app.api.investigations import router as investigations_router
from app.core.config import get_settings

settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(health_router)
app.include_router(auth_router)
app.include_router(investigations_router)
app.include_router(evidence_router)
app.include_router(audit_router)


@app.on_event("startup")
async def startup() -> None:
    # SQLite-only local bootstrapping is useful for offline mode. Production
    # schema changes are handled exclusively through Alembic.
    if settings.database_url.startswith("sqlite"):
        from app.core.database import engine
        from app.core.models import Base
        import app.auth.entities  # noqa: F401
        import app.investigations.entities  # noqa: F401
        import app.investigations.evidence  # noqa: F401
        import app.investigations.audit  # noqa: F401

        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
