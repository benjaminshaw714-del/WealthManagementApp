import os
from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

DEMO_MODE = os.getenv("DEMO_MODE", "").strip().casefold() in {"true", "1"}
DATABASE_DIRECTORY = Path(__file__).resolve().parents[1]
DATABASE_PATH = DATABASE_DIRECTORY / (
    "demo.sqlite3" if DEMO_MODE else "Databases.sqlite3"
)
DATABASE_URL = f"sqlite:///{DATABASE_PATH}"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def migrate_monthly_records_table(database_engine: Engine = engine) -> None:
    with database_engine.begin() as connection:
        tables = set(inspect(connection).get_table_names())
        has_old_table = "monthly_records" in tables
        has_new_table = "test_monthly_records" in tables

        if has_old_table and has_new_table:
            raise RuntimeError(
                "Both monthly_records and test_monthly_records exist. "
                "Resolve the duplicate tables before starting the API."
            )

        if has_old_table:
            connection.exec_driver_sql(
                "ALTER TABLE monthly_records RENAME TO test_monthly_records"
            )

        if has_old_table or has_new_table:
            indexes = inspect(connection).get_indexes("test_monthly_records")
            index_names = {index["name"] for index in indexes}
            if "ix_monthly_records_month_type" in index_names:
                connection.exec_driver_sql("DROP INDEX ix_monthly_records_month_type")
            if "ix_test_monthly_records_month_type" not in index_names:
                connection.exec_driver_sql(
                    "CREATE INDEX ix_test_monthly_records_month_type "
                    "ON test_monthly_records (month, record_type)"
                )


def migrate_estimated_columns(database_engine: Engine = engine) -> None:
    with database_engine.begin() as connection:
        inspector = inspect(connection)
        tables = set(inspector.get_table_names())
        for table_name in ("income_transactions", "tax_transactions"):
            if table_name not in tables:
                continue
            columns = {column["name"] for column in inspector.get_columns(table_name)}
            if "is_estimated" not in columns:
                connection.exec_driver_sql(
                    f"ALTER TABLE {table_name} "
                    "ADD COLUMN is_estimated INTEGER NOT NULL DEFAULT 0"
                )


class Base(DeclarativeBase):
    pass


def get_session() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session
