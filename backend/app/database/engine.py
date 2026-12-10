"""SQLAlchemy 2.0 engine and session management."""
from typing import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

import logging
from config import settings

logger = logging.getLogger("speakflow.db")


class Base(DeclarativeBase):
    """Declarative base class for all ORM models."""


engine_kwargs = {}
database_url = settings.database_url

if database_url.startswith("sqlite"):
    engine_kwargs["connect_args"] = {"check_same_thread": False}
elif database_url.startswith("postgresql"):
    engine_kwargs["connect_args"] = {"connect_timeout": 3}

try:
    engine = create_engine(database_url, **engine_kwargs)
    with engine.connect() as _test_conn:
        pass
except Exception as _exc:
    if database_url.startswith("postgresql"):
        logger.warning(
            "PostgreSQL is unreachable (%s). Seamlessly falling back to local SQLite speakflow.db",
            _exc,
        )
        sqlite_path = settings.upload_dir.parent / "speakflow.db"
        database_url = f"sqlite:///{sqlite_path}"
        engine_kwargs = {"connect_args": {"check_same_thread": False}}
        engine = create_engine(database_url, **engine_kwargs)
    else:
        raise

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a database session."""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def check_and_apply_migrations() -> None:
    """Ensure newly introduced columns exist in database without losing data, dialect-agnostic."""
    from sqlalchemy import inspect, text

    with engine.connect() as conn:
        try:
            inspector = inspect(engine)
            table_names = set(inspector.get_table_names())

            # 1. Migrate sessions table
            if "sessions" in table_names:
                existing_cols = {col["name"] for col in inspector.get_columns("sessions")}
                if "round_type" not in existing_cols:
                    conn.execute(
                        text("ALTER TABLE sessions ADD COLUMN round_type VARCHAR(32) DEFAULT 'jam'")
                    )
                if "overall_score" not in existing_cols:
                    conn.execute(text("ALTER TABLE sessions ADD COLUMN overall_score FLOAT"))
                if "round_metadata" not in existing_cols:
                    conn.execute(
                        text("ALTER TABLE sessions ADD COLUMN round_metadata JSON DEFAULT '{}'")
                    )
                if "report" not in existing_cols:
                    conn.execute(text("ALTER TABLE sessions ADD COLUMN report JSON"))
                conn.commit()

            # 2. Migrate users table for multi-round resume support
            if "users" in table_names:
                user_cols = {col["name"] for col in inspector.get_columns("users")}
                if "resume_path" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN resume_path VARCHAR(500)"))
                if "resume_name" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN resume_name VARCHAR(255)"))
                conn.commit()
            # 3. jam_scores.prosody/confidence became nullable ("not measured" instead of a fake 50)
            if "jam_scores" in table_names:
                notnull = [c["name"] for c in inspector.get_columns("jam_scores")
                           if c["name"] in ("prosody", "confidence") and not c.get("nullable", True)]
                if notnull and engine.dialect.name == "sqlite":
                    from app.models.jam_v3 import JamScore
                    cols = ", ".join(c.name for c in JamScore.__table__.columns)
                    conn.execute(text("ALTER TABLE jam_scores RENAME TO jam_scores_old"))
                    conn.commit()
                    JamScore.__table__.create(bind=conn)
                    conn.execute(text(f"INSERT INTO jam_scores ({cols}) SELECT {cols} FROM jam_scores_old"))
                    conn.execute(text("DROP TABLE jam_scores_old"))
                    conn.commit()
                elif notnull:
                    for col in notnull:
                        conn.execute(text(f"ALTER TABLE jam_scores ALTER COLUMN {col} DROP NOT NULL"))
                    conn.commit()
        except Exception:
            # Table might not exist yet; Base.metadata.create_all handles initial creation
            pass

