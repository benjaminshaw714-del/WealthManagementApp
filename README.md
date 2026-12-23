# Wealth Management

A local-first personal finance dashboard that reconciles cash activity and
investment performance through a clear mass-balance model:

```text
Wealth change = Income - Expenses - Taxes + Investment gains/losses
```

Investment contributions and withdrawals move between the Cash Tank and
Investment Reactor, so they cancel in total wealth. The app has five modules:

- **Overview** — Sankey and Cash Tank / Investment Reactor visualizations,
  wealth history, and key rates.
- **Income** — Track and review income transactions.
- **Expenses** — Categorize, import, and review expenses.
- **Taxes** — Record estimated or confirmed tax payments.
- **Investments** — Import brokerage activity and review holdings, returns,
  allocations, and cash flow.

## Quick start with synthetic demo data

Requires Python 3, Node.js, and npm. From the repository root, start the backend
in a terminal:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
DEMO_MODE=true uvicorn app.main:app --reload
```

In a second terminal, start the frontend:

```bash
cd frontend
npm ci
npm run dev
```

Open the local URL printed by Vite (normally `http://localhost:5173`). Demo mode
uses `backend/demo.sqlite3` and automatically seeds synthetic transactions;
it never uses the normal local database.

## Run with your own local data

Use the same setup above, but start the backend without `DEMO_MODE=true`:

```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --reload
```

Normal mode stores data in `backend/Databases.sqlite3`. SQLite databases,
brokerage/expense exports, environment files, and build artifacts are ignored
by Git and remain on the local machine. Do not commit or publish personal
financial exports.

## Privacy and screenshots

Use **Privacy Mode** in the sidebar or press **Shift+P** to blur financial
figures while demoing. The setting is stored in this browser's local storage.
SVG financial labels use masked glyphs as a fallback; labels and chart shapes
remain visible.

<!-- Add DEMO_MODE screenshots here -->

<!-- ![Overview demo screenshot](docs/screenshots/overview-demo.png) -->
<!-- ![Investments demo screenshot](docs/screenshots/investments-demo.png) -->

See the [backend README](backend/README.md) and
[frontend README](frontend/README.md) for API, data model, and module details.
