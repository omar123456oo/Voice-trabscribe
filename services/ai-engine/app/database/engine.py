"""Database engine creation, pragmas, migrations and transaction scope."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def db_path(data_dir: Path) -> Path:
    return Path(data_dir) / "database" / "ovi.db"


def _on_connect(dbapi_conn, _record) -> None:
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=5000")
    cur.close()


def make_engine(path: Path) -> Engine:
    path.parent.mkdir(parents=True, exist_ok=True)
    eng = create_engine(URL.create("sqlite", database=str(path)))
    event.listen(eng, "connect", _on_connect)
    return eng


def run_migrations(eng: Engine) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    with eng.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


def init_database(data_dir: Path) -> Engine:
    """Open (creating if needed) <data_dir>/database/ovi.db and upgrade it to the latest schema."""
    eng = make_engine(db_path(data_dir))
    run_migrations(eng)
    return eng


def schema_revision(eng: Engine) -> str | None:
    with eng.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


_factories: dict[int, sessionmaker] = {}


@contextmanager
def session_scope(eng: Engine) -> Iterator[Session]:
    """Commit on success, roll back on any exception."""
    factory = _factories.setdefault(id(eng), sessionmaker(bind=eng, expire_on_commit=False))
    session = factory()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()
