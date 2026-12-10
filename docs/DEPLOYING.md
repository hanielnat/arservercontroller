# Deploying ARServerController

## Docker images

ARServerController needs two Docker images:

- `arservercontroller:latest` for the dashboard and API
- `arserver:latest` for each managed Arma Reforger server

Build both locally:

```bash
docker build -t arservercontroller:latest .
./scripts/build-ar-image.sh
```

The server image is large because it includes SteamCMD and the Arma Reforger dedicated server files.

## Start the application

Create `.env` in the project root:

```text
ENVIRONMENT=production
```

Start the application:

```bash
docker compose up -d
```

ARServerController listens on `127.0.0.1:8000`.

## Updates

Pull or rebuild the controller image, then recreate the container:

```bash
docker compose pull
docker compose up -d --build
```

After updating the server image, existing containers may need to be recreated before the new image is used.

## Persistent data

The `arservercontroller-data` volume contains the database, logs, and server profiles with reforger addons, logs and `ownerToken.bin`. Back up this volume before changing or moving the host.

## Network access

Docker Compose currently exposes ARServerController only on the host loopback address. Put it behind a reverse proxy if it must be reachable from another machine.

Limit access to trusted users and networks. The controller can create, start, stop, and delete Docker containers.
