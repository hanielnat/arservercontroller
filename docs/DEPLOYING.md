# Deploying ARServerController

## Docker images

ARServerController needs two Docker images:

- `hanielnat/arservercontroller` for the dashboard and API
- `hanielnat/arserver` for each managed Arma Reforger server

The Compose setup currently builds and uses local names: `arservercontroller:latest` and `arserver:latest`. To use published images, update the controller image and set `CONTAINER_IMAGE_NAME` to the desired published Reforger image tag.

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

If local access to that volume is desired, change the mount point in the [`docker-compose.yml`](../docker-compose.yml) file, do:

1) Replace volumes with this:

```yml
volumes:
    - /var/run/docker.sock:/var/run/docker.sock
    - /opt/docker/arservercontroller:/arservercontroller/data
```

2) Then comment or remove this:

```yaml
volumes:
    arservercontroller-data:
```

## Network access

Docker Compose currently exposes ARServerController only on the host loopback address. Put it behind a reverse proxy if it must be reachable from another machine.

Limit access to trusted users and networks. The controller can create, start, stop, and delete Docker containers.
