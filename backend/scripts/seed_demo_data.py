#!/usr/bin/env python3
"""Seed the isolated demo database without consulting DEMO_MODE."""

import argparse
from pathlib import Path
import sys

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIRECTORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIRECTORY))

from app.database import Base  # noqa: E402
from app.demo_data import reset_demo_data, seed_demo_data  # noqa: E402
from app import models as _models  # noqa: E402,F401


DEMO_DATABASE_PATH = BACKEND_DIRECTORY / "demo.sqlite3"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reset",
        action="store_true",
        help="clear demo transactions before seeding them again",
    )
    arguments = parser.parse_args()

    demo_engine = create_engine(
        f"sqlite:///{DEMO_DATABASE_PATH}",
        connect_args={"check_same_thread": False},
    )
    try:
        Base.metadata.create_all(bind=demo_engine)
        DemoSession = sessionmaker(
            bind=demo_engine,
            autoflush=False,
            expire_on_commit=False,
        )
        with DemoSession() as session:
            if arguments.reset:
                reset_demo_data(session)
            inserted = seed_demo_data(session)
        print(
            f"Seeded {inserted} demo transactions in {DEMO_DATABASE_PATH}"
            if inserted
            else f"Demo database already contains transactions: {DEMO_DATABASE_PATH}"
        )
    finally:
        demo_engine.dispose()


if __name__ == "__main__":
    main()
