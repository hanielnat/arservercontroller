# ARServerController

[![License](https://img.shields.io/github/license/hanielnat/arservercontroller)](LICENSE)
[![CI](https://github.com/hanielnat/arservercontroller/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/hanielnat/arservercontroller/actions/workflows/ci.yml)
[![Version](https://img.shields.io/github/v/tag/hanielnat/arservercontroller)](https://github.com/hanielnat/arservercontroller/tags)

ARServerController is a web dashboard for creating and managing Arma Reforger dedicated servers in Docker containers. It is designed for small private communities.

> NOTE
>
> *This project is in a MVP/alpha state now, so make backups and beware of bugs or inconsistencies.*

## Features

- Create, start, stop, and restart servers
- Edit server configuration
- Monitor container and Reforger process status
- View Reforger and container logs
- Automatically update the server binary with SteamCMD
- Manage Docker containers from one interface

## Screenshots

| App dashboard | Logs page |
| --- | --- |
| ![App dashboard](./.github/assets/demo_N8bR.png) | ![Logs page](./.github/assets/demo_mR2m.png) |
| Server creation page | Server creation progress |
| ![Server creation page](./.github/assets/demo_0K3X.png) | ![Server creation progress](./.github/assets/demo_Qa28.png) |
| Server creation result | Server settings |
| ![Server creation result](./.github/assets/demo_HDoX.png) | ![Server settings](./.github/assets/demo_PNvl.png) |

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
