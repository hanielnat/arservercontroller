# ARServerController

ARServerController is a web dashboard for creating and managing Arma Reforger dedicated servers in Docker containers. It is designed for small private communities. It is in a MVP state now, so make backups and beware of bugs or inconsistencies.

## Features

- Create, start, stop, and restart servers
- Edit server configuration
- Monitor container and Reforger process status
- View Reforger and container logs
- Manage Docker containers from one interface

## Requirements

- Docker Engine
- Docker Compose
- Linux host with access to `/var/run/docker.sock`
- Enough host resources for the server containers

## Quick start

Build the Arma Reforger server image:

```bash
./scripts/build-ar-image.sh
```

Create the application environment file:

```bash
cat > .env <<'EOF'
ENVIRONMENT=production
EOF
```

Build and start ARServerController:

```bash
docker compose up -d --build
```

Open `http://127.0.0.1:8000`.

The application stores its database and server configuration in the `arservercontroller-data` Docker volume.

Docker socket access gives the application full control over containers on the host. Run it only in a trusted environment.

For configuration and deployment details, see [docs/DEPLOYING.md](docs/DEPLOYING.md).

## Development

Backend:

```bash
uv sync --all-packages --all-groups
cd apps/server
uv run uvicorn arservercontroller.main:app --reload
```

Frontend:

```bash
bun install
bun run --cwd apps/web dev
```
