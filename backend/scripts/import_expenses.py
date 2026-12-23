import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import Base, SessionLocal  # noqa: E402
from app.expense_import import (  # noqa: E402
    CsvAlreadyImportedError,
    CsvImportValidationError,
    import_expenses_csv,
)
from app.expense_service import seed_expense_categories  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate and import an expense CSV into the app's SQLite database."
    )
    parser.add_argument("csv_file", type=Path, help="Path to a UTF-8 CSV file")
    args = parser.parse_args()

    try:
        content = args.csv_file.read_bytes()
    except OSError as error:
        print(f"Could not read {args.csv_file}: {error}", file=sys.stderr)
        return 1

    try:
        with SessionLocal() as session:
            Base.metadata.create_all(bind=session.get_bind())
            seed_expense_categories(session)
            result = import_expenses_csv(session, content, args.csv_file.name)
    except CsvImportValidationError as error:
        for message in error.errors:
            print(message, file=sys.stderr)
        return 1
    except CsvAlreadyImportedError as error:
        print(str(error), file=sys.stderr)
        return 1

    print(
        f"Imported {result.rowsImported} expenses from {result.filename}. "
        f"Created {result.categoriesCreated} categories and "
        f"{result.subcategoriesCreated} subcategories."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
