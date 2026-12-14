import os
import subprocess
import sys
from pathlib import Path


def test_worker_import_registers_all_foreign_key_models() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite+aiosqlite:///./worker_import_test.db"

    subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import app.investigations.tasks; "
                "from app.core.models import Base; "
                "Base.metadata.sorted_tables; "
                "assert {'users', 'investigations', 'evidence', "
                "'investigation_audit_events'} <= set(Base.metadata.tables)"
            ),
        ],
        cwd=backend_dir,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
