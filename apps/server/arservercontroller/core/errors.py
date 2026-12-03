from fastapi import status


class AppError(Exception):
    def __init__(
        self, message: str, status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    ):
        self.status_code = status_code
        super().__init__(message)


class ServerNotFoundError(AppError):
    def __init__(self, server_id: str = "unknown"):
        self.server_id = server_id
        super().__init__("Server not found", status.HTTP_404_NOT_FOUND)


class ServerCreationError(AppError):
    def __init__(
        self, message: str, server_id: str = "unknown", phase: str = "unknown"
    ):
        self.server_id = server_id
        self.phase = phase
        super().__init__(f"Server creation error: {message}")


class ContainerNotFoundError(AppError):
    def __init__(self, container_id: str = "unknown"):
        self.container_id = container_id
        super().__init__("Container not found", status.HTTP_404_NOT_FOUND)


class ContainerIdUndefinedError(AppError):
    def __init__(self):
        super().__init__(
            "Container ID undefined or empty", status.HTTP_422_UNPROCESSABLE_CONTENT
        )


class ContainerNameAlreadyUsedError(AppError):
    def __init__(self, name: str = "unknown"):
        self.name = name
        super().__init__(
            "Container name is already used",
            status.HTTP_409_CONFLICT,
        )


class ContainerPortAlreadyUsedError(AppError):
    def __init__(self, port_type: str = "bindPort", port: int = 0):
        self.port_type = port_type
        self.port = port
        super().__init__(
            f"Container port is already used (type='{self.port_type}', port='{self.port}')",
            status.HTTP_409_CONFLICT,
        )


class ContainerNotRunningError(AppError):
    def __init__(self):
        super().__init__("Container is not running")


class AgentError(AppError):
    pass


class AgentRequestError(AgentError):
    def __init__(self, message, base_url: str = "http://127.0.0.1", endpoint: str = ""):
        self.base_url = base_url
        self.endpoint = endpoint
        super().__init__(
            f"Error sending request to container agent (baseUrl='{self.base_url}', endpoint='{self.endpoint}'): {message}"
        )
