"""Test isolation: every pytest run gets its own throw-away PostgreSQL schema in the test database (created and
migrated here, dropped at exit), so parallel runs (review + QA) or a running dev site can never touch each other's
rows. Runs at import time because test modules read UAVATAR_TEST_DATABASE_URL when they are imported."""
import atexit
import os
import subprocess
import sys
import uuid

os.environ.setdefault("UAVATAR_SECRET_KEY", "test-secret-key-0123456789-abcdefghij")   # tests only (>= 32 chars)

_APP, _OWNER = os.environ.get("UAVATAR_TEST_DATABASE_URL"), os.environ.get("UAVATAR_TEST_MIGRATION_DATABASE_URL")
if _APP and _OWNER and "search_path" not in _APP:
    from sqlalchemy import create_engine, text

    schema = "t_" + uuid.uuid4().hex[:10]
    app_role = _APP.split("://", 1)[1].split(":", 1)[0]
    with create_engine(_OWNER).begin() as c:
        c.execute(text(f'CREATE SCHEMA "{schema}"'))
        c.execute(text(f'GRANT USAGE ON SCHEMA "{schema}" TO "{app_role}"'))
        c.execute(text(f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{schema}" GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO "{app_role}"'))
    opt = f"options=-csearch_path%3D{schema}"
    join = lambda u: u + ("&" if "?" in u else "?") + opt  # noqa: E731
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=here, check=True, capture_output=True,
                   env={**os.environ, "UAVATAR_MIGRATION_DATABASE_URL": join(_OWNER)})
    os.environ["UAVATAR_TEST_DATABASE_URL"] = join(_APP)

    @atexit.register
    def _drop():
        with create_engine(_OWNER).begin() as c:
            c.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
