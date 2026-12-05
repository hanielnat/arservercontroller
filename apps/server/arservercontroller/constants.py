from enum import StrEnum, auto

AGENT_CONTAINER_NETWORK_NAME: str = "arserver-net"
DEFAULT_CONTAINER_IMAGE_NAME: str = "arserver:latest"
DEFAULT_TEST_CONTAINER_IMAGE_NAME: str = "arserver-mock:latest"
SERVER_SCHEMA_VERSION: str = "0.0.1"


class ServerStatusEnum(StrEnum):
    RUNNING = auto()
    CREATED = auto()
    EXITED = auto()
    PAUSED = auto()
    RESTARTING = auto()
    REMOVING = auto()
    DEAD = auto()


RECREATE_FIELDS: frozenset[str] = frozenset(
    {
        "name",
        "bind_port",
        "a2s_port",
        "rcon_port",
        "environment",
        "extra_ports",
    }
)
