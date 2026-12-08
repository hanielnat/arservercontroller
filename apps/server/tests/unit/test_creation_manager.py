from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from arservercontroller.core.errors import ContainerPortAlreadyUsedError
from arservercontroller.db.models.server import Server
from arservercontroller.schemas.server_config import ServerConfig
from arservercontroller.services.controller import ServerController
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session


@pytest.mark.asyncio
async def test_add_server_rejects_port_used_by_another_server(
    db_session: Session, mocker: MockerFixture
) -> None:
    existing_config = ServerConfig(
        name="existing-server",
        bind_port=21001,
        a2s_port=21002,
        rcon_port=21003,
        reforger_config={},
    )
    existing_server = Server(id=existing_config.id, name=existing_config.name)
    existing_server.serverConfigData = existing_config
    db_session.add(existing_server)
    db_session.commit()

    creation_manager = mocker.Mock()
    creation_manager.start_creation = AsyncMock()
    docker_manager = mocker.Mock()
    docker_manager.container_exists.return_value = False
    controller = ServerController(
        db=db_session,
        docker_client=mocker.Mock(),
        docker_manager=docker_manager,
        creation_manager=creation_manager,
    )
    new_config = ServerConfig(
        name="new-server",
        bind_port=22001,
        a2s_port=21002,
        rcon_port=22003,
        reforger_config={},
    )

    new_server = Server(id=uuid4(), name=new_config.name)
    new_server.serverConfigData = new_config
    result = await controller.add_server(new_server)

    assert result.is_err()
    error = result.error()
    assert isinstance(error, ContainerPortAlreadyUsedError)
    assert error.port_type == "a2sPort"
    assert error.port == 21002
    creation_manager.start_creation.assert_not_awaited()
