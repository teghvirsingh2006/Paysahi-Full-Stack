# Repository Guidelines

## Project Structure & Module Organization

`backend/app/` contains the FastAPI application: `api/` for routes and dependencies, `core/` for security, `database/` for connections, `models/` for SQLAlchemy models, and `schemas/` for Pydantic schemas. Database configuration and the application entry point are in `backend/app/config.py` and `backend/app/main.py`. Alembic configuration and revision scripts live in `backend/alembic.ini` and `backend/migrations/`. `backend/tests/` is reserved for tests. `data/raw/` and `data/processed/` are data locations; generated processed data is ignored. `frontend/`, `simulator/`, and `docs/` are currently empty scaffolding directories.

## Build, Test, and Development Commands

Run commands from `backend/` unless noted:

- `python -m venv venv` creates a local Python environment.
- `venv\Scripts\Activate.ps1` activates it in PowerShell; use `source venv/bin/activate` on Unix-like systems.
- `pip install -r requirements.txt` installs backend dependencies.
- `uvicorn app.main:app --reload` starts the development API with reload.
- `alembic upgrade head` applies database migrations; configure the database through the backend environment settings first.
- `pytest` runs tests when test modules are added. No test suite is currently present.

## Coding Style & Naming Conventions

Use four spaces for Python indentation and keep modules focused on the existing package boundaries. Use `snake_case` for modules, functions, and variables; use `PascalCase` for classes and SQLAlchemy models. Name migration files with Alembic revision IDs and concise descriptions. No formatter or linter is configured in the repository, so keep changes consistent with neighboring code.

## Testing Guidelines

Place backend tests under `backend/tests/`, using `test_*.py` filenames and `test_*` functions for pytest discovery. Add coverage for changed route, schema, security, or persistence behavior. Run `pytest` from `backend/` before submitting tests or behavior changes.

## Commit & Pull Request Guidelines

Recent commits use short imperative subjects, for example `Implement user authentication and JWT protection`. Follow that style and keep each commit focused. Pull requests should describe the behavior changed, note any migration or configuration impact, and include the commands used to verify the change. Link a related issue when one exists; include screenshots for future UI changes.

## Security & Configuration

Keep credentials and local settings in `backend/.env`; never commit secrets. Check `.gitignore` before adding generated files, environments, or processed data. Avoid placing real payment or personal data in fixtures or logs.


## AI Agent Rules — PaySahi

### Project Preservation
- This is an existing project. Never recreate it from scratch.
- Preserve existing database tables, migrations, Git history and architecture.
- Inspect files before modifying them.
- Do not delete or overwrite existing files without explicit approval.

### Database Safety
- Never drop, truncate or recreate database tables.
- Never reset the PostgreSQL database.
- Never delete or rewrite existing Alembic migrations.
- Explain proposed schema changes before implementing them.
- Never run destructive database commands without explicit approval.

### Security
- Never read, print, expose or commit secrets from `.env`.
- Never hardcode credentials, JWT secrets or API keys.
- Do not use real banking, UPI or personal customer data.
- Follow secure authentication and authorization practices.

### Development Workflow
- Implement one logical feature at a time.
- Prefer grouped commands for independent, repetitive operations.
- Write automated tests for new functionality.
- Run relevant tests after code changes.
- Fix errors before declaring a task complete.
- Explain important architectural decisions and changes.

### Git Rules
- Never run git reset, git clean or destructive Git commands without approval.
- Never commit or push without explicit user approval.
- Inspect staged changes before committing.
- Never stage `.env`, credentials, tokens or generated files containing secrets.

### Reporting
After every development task, report:
1. Files created or modified.
2. Functionality implemented.
3. Tests executed and their results.
4. Known issues or incomplete work.
5. Recommended next step.

The project owner is a beginner. Keep explanations clear and practical.
