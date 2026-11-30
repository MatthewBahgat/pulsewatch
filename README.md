# PulseWatch

Website uptime and Lighthouse performance monitoring. See `IMPLEMENTATION_STATUS.md` for the
current phase and `docs/` for the design (ADRs, data model, API contract).

## Run locally (Windows PowerShell, Docker Desktop with WSL2)

```powershell
Copy-Item .env.example .env          # then edit POSTGRES_PASSWORD and DATABASE_URL to match
docker compose up -d --build         # includes isolated Lighthouse runner + egress proxy
curl.exe http://localhost:8000/health/live
curl.exe http://localhost:8000/health/ready
```

API docs: http://localhost:8000/docs

## Run the dashboard

With the API stack running, start the React dashboard in a second PowerShell window:

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173; the development dashboard opens directly without a sign-in screen.
It uses the sole existing user workspace when one is available, otherwise a dedicated local
workspace. Use **Add website** to save a public URL and uptime interval; scheduled and manual checks run through the uptime worker. Use
**Quick tests** to submit an on-demand Lighthouse audit, follow its status, and view normalized
scores and the full JSON report. Browser tests run in a restricted container and egress through a
proxy that blocks non-public destinations. Website and test data remain scoped to the local
workspace. Account-based authentication is still enforced outside development mode.
Edit a website to enable recurring Lighthouse audits independently of uptime checks, choose a
minimum six-hour interval, device profiles, and categories. Scheduled audits appear in the saved
test history and run on the dedicated performance worker.
In **Settings**, configure in-app and email incident notifications. Email is off until enabled;
enabled messages are queued to the notification worker and captured locally by Mailpit at
http://localhost:8025. Configure `SMTP_HOST`, `SMTP_PORT`, and `SMTP_FROM` for a real SMTP relay;
set `SMTP_STARTTLS=true` when the relay supports STARTTLS. `SMTP_USERNAME` and `SMTP_PASSWORD` are
optional, but PulseWatch requires STARTTLS whenever authentication is configured.

## Run the backend outside Docker

```powershell
docker compose up -d postgres redis
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1         # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload
```

## Tests

Backend checks run inside the API image because local Windows Python may differ. Tests need PostgreSQL. They use a separate `<database>_test` database (created automatically
on a fresh compose volume by `infra/docker/postgres-init.sql`) and refuse to run against any
database whose name does not end in `_test`.

```powershell
cd backend
docker compose exec api pytest
docker compose exec api ruff check .
docker compose exec api ruff format --check .
```

If your compose volume already existed before the init script was added, create the test database once:

```powershell
docker compose exec postgres psql -U pulsewatch -c "CREATE DATABASE pulsewatch_test;"
```

Run the browser acceptance flow against an isolated database and Redis queue. On first use, install
the Playwright browser with `npx playwright install chromium` from `frontend`.

```powershell
./scripts/run-e2e.ps1
```

The script recreates only `pulsewatch_e2e`, starts a temporary API and queue workers, then removes
the temporary API and database when the browser run finishes. The Quick Test response is fixture
driven in this browser test; API, worker, and Lighthouse runner behavior is covered separately.

## Migrations

```powershell
cd backend
alembic revision --autogenerate -m "describe change"   # always review the generated file
alembic upgrade head
alembic downgrade -1
```
