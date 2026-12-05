from typing import Annotated

from docker import DockerClient
from docker.errors import DockerException
from fastapi import Depends
from sqlalchemy.orm import Session

from arservercontroller.core.errors import AppError
from arservercontroller.db.session import get_db

type DbSessionDep = Annotated[Session, Depends(get_db)]

import docker

_docker_client: DockerClient | None = None


def get_docker_client() -> DockerClient:
    global _docker_client
    if _docker_client is None:
        try:
            _docker_client = docker.from_env()
        except DockerException as e:
            raise AppError(
                "Could not connect to docker daemon, can't create docker_client"
            ) from e

    return _docker_client


type DockerClientDep = Annotated[DockerClient, Depends(get_docker_client)]
