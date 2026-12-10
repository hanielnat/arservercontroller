# Agent Guidelines for ARServerController

This document provides clear instructions for AI coding agents (Cursor, Copilot, Claude, etc.) working on **ARServerController** — a lightweight, self-hosted dashboard for managing a small number of Arma Reforger dedicated servers in Docker containers.

You are an expert Python and TypeScript with React developer.

## Project Overview

ARServerController is a minimal web dashboard to create, start, stop, and monitor Arma Reforger dedicated servers running inside Docker containers.
It targets **small private groups** (typically 3–20 servers) and is explicitly **not** designed for large-scale or public use.

**Core priorities:**
- Working code and developer productivity over perfect architecture
- Keep everything simple, readable, and fast to iterate on
- Focus on real usability for private Arma Reforger communities

Backend tech stack:
- Python and FastAPI in `apps/server/pyproject.toml`
- Python package and dependency management with uv
- Docker SDK for container management
- SQLite and SQLAlchemy with Alembic migrations
- Python sidecar agent in `apps/agent-service`

Frontend tech stack:
- React, TypeScript, TanStack Router, TanStack Query, Tailwind, and Vite
- Package and dependency management with Bun

Current main features:
- Docker-based server management (`ServerController`)
- Docker container management (`DockerContainerManager`)
- Background server creation (`ServerCreationManager`)
- Event bus for server creation and container activity (`ServerEventBus`)
- Container agent sidecar for Reforger process and log management
- Server configuration stored in SQLite and synchronized to server profile files
- Reforger and Docker container log streams

Current flow for creating a server:
1. `POST /api/v1/servers` creates the database row and server configuration.
2. `ServerCreationManager` queues creation and calls `DockerContainerManager` to create the container.
3. Creation progress is streamed over `GET /api/v1/servers/ws/{server_id}/creation`.

## Setup and Development Environment

**Recommended workflow:**
1. Run `uv sync --all-packages --all-groups` to install backend dependencies.
2. Run `bun install` to install frontend dependencies.

**Devcontainer**:
1. Open the repository in VS Code with the Dev Container extension.
2. The container automatically runs `.devcontainer/install-dependencies.sh`.

**Common commands** (run from project root):
- Backend dev server: `cd apps/server && uv run uvicorn arservercontroller.main:app --reload`
- Frontend dev server: `bun run --cwd apps/web dev`
- Run backend tests: `uv run pytest`
- Run backend lint: `uv run ruff check`
- Run backend types: `uv run ty check`
- Run frontend tests: `bun run --cwd apps/web test --run`
- Run frontend lint: `bun run --cwd apps/web lint`
- Build frontend: `bun run --cwd apps/web build`
- Run migrations: `cd apps/server && uv run alembic upgrade head`

## Build, Test and Validation Commands

**Backend:**
- Run a specific test: `uv run pytest apps/server/tests/unit/test_utils_errors.py::test_pattern_matching_ok`
- Run database migrations: `cd apps/server && uv run alembic upgrade head`
- Run Alembic commands: `cd apps/server && uv run alembic <YOUR_COMMAND>`

**Frontend:**
- Dev: `bun run --cwd apps/web dev`
- Tests: `bun run --cwd apps/web test --run`
- Lint: `bun run --cwd apps/web lint`
- Format check: `bun run --cwd apps/web fmt:check`
- Build: `bun run --cwd apps/web build`

## Project Structure

```
apps/server/
├── arservercontroller/          # Main package
│   ├── api/v1/                  # FastAPI routers
│   ├── services/                # Business logic (controller, Docker, creation, users)
│   ├── db/                      # SQLAlchemy models and session
│   ├── schemas/                 # Pydantic models
│   └── utils/                   # Shared utilities (Result, directories, errors)
├── tests/
│   ├── unit/
│   └── integration/
├── alembic/                     # Database migrations
└── tasks.py                     # Project task runner

apps/agent-service/
├── src/sidecar/                 # Sidecar API and process management
└── tests/                       # Sidecar tests

apps/web/
├── src/
│   ├── api/
│   ├── components/
│   ├── features/
│   ├── hooks/
│   ├── routes/
│   ├── types/
│   └── lib/
└── tests/

docs/
├── DEPLOYING.md                 # Deployment and operations guide
└── TODO.md                      # Project TODO list
```

**Important files:**
- `apps/server/arservercontroller/services/docker.py` → `DockerContainerManager` (main Docker logic)
- `apps/server/arservercontroller/services/controller.py` → `ServerController` (main server logic)
- `apps/server/arservercontroller/services/creation_manager.py` → Server creation jobs
- `apps/agent-service/src/sidecar/agent.py` → Agent sidecar process and log management
- `apps/server/arservercontroller/main.py` → FastAPI app entrypoint
- `apps/server/arservercontroller/constants.py` → Directory manager & enums
- `apps/server/arservercontroller/core/config.py` → App configuration (prod, dev, test, etc.)

## Code Style

**Python**
- Modern PEP 8 / Ruff compatible
- Double quotes preferred
- Strong typing preferred; use `Any` or `object` only when necessary

**TypeScript / React**
- 4-space indent
- Double quotes
- Prefer existing TanStack and shadcn-style patterns
- Single-line conditionals must have braces:

```ts
if (condition) {
    doThing()
}
else {
    doOther()
}
```

**React / TSX**
- 2-space indent in JSX
- Prefer one element or prop per line for readable markup

## Boundaries, Constraints and Best Practices

Constraints & Boundaries:
- **Refer to `docs/TODO.md` only** for tasks to work if no task were given. Ignore all TODOs in code.
- **Do not** introduce new heavy dependencies without asking first.
- **Before changing the stack** (new libraries, major version bumps, new frameworks): ask for confirmation and explain productivity gain.
- **Target scale**: 3–20 servers max. Do not optimize for hundreds of servers.
- **Simple codebase**: Keep architecture simple. Avoid heavy abstraction layers. Ask for permission if doing large refactorings is beneficial in the long term.

Best Practices:
- Check surrounding code for patterns, best practices, naming conventions and architectural choices in the file/directory of the work.
- Prefer extending existing patterns, over creating new ones.
- Break large changes into tracked steps, decompose substantial work into manageable subtasks. Track progress to prevent scope creep and missed items. Use TODO list tools to maintain a checklist.
- Batch multiple edits instead of sequential single edits. Use batch edit tools if available.
- Simple & readable > "future-proof"
- Favor clear names over explanatory comments
- Prefer to not write comments, only do when logic is implicit and important enough given the project goals to be explained
- No Unicode drawing characters in comments, for example "→" or "←"
- No em-dashes in comments

Documentation:

After any code change, update relevant docs before committing:

- `docs/TODO.md` - remove tasks from the file if they are finished
- `AGENTS.md` directory structure - update when adding or removing source files
- `README.md` and `docs/DEPLOYING.md` - keep user-facing setup and deployment instructions accurate

**When in doubt:**
- Keep it simple
- Make it work first
- Make it readable
- Ask if you're unsure about a design decision

---

**Last updated:** December 2026