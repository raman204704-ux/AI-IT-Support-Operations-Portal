import logging
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from app.config import settings

logger = logging.getLogger(__name__)

database_url = settings.DATABASE_URL
connect_args = {}

if database_url.startswith("sqlite"):
    connect_args = {"check_same_thread": False}

try:
    engine = create_engine(database_url, connect_args=connect_args)
    # Test connection
    with engine.connect() as conn:
        pass
except Exception as e:
    logger.warning(
        f"Failed to connect to primary database ({database_url}): {e}. "
        "Falling back to local SQLite database (sqlite:///./it_support.db)."
    )
    database_url = "sqlite:///./it_support.db"
    connect_args = {"check_same_thread": False}
    engine = create_engine(database_url, connect_args=connect_args)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    from sqlalchemy import inspect, text
    from app import models  # noqa: F401
    Base.metadata.create_all(bind=engine)

    # Safely add new summary columns to existing conversations table if upgrading
    inspector = inspect(engine)
    if "conversations" in inspector.get_table_names():
        existing_cols = {col["name"] for col in inspector.get_columns("conversations")}
        with engine.begin() as conn:
            if "category" not in existing_cols:
                conn.execute(text("ALTER TABLE conversations ADD COLUMN category VARCHAR(100) NOT NULL DEFAULT 'General'"))
            if "problem_summary" not in existing_cols:
                conn.execute(text("ALTER TABLE conversations ADD COLUMN problem_summary TEXT"))
            if "solution_summary" not in existing_cols:
                conn.execute(text("ALTER TABLE conversations ADD COLUMN solution_summary TEXT"))

    logger.info("Database tables initialized successfully.")
