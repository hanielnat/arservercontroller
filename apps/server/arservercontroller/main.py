from contextlib import asynccontextmanager
from logging import Logger

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from arservercontroller.api.dependencies import get_docker_client
from arservercontroller.api.v1.servers import server_router
from arservercontroller.core.config import BaseConfig, DevelopmentConfig, get_config
from arservercontroller.core.errors import (
    AgentHTTPError,
    AppError,
    ContainerNotFoundError,
    ServerNotFoundError,
)
from arservercontroller.db.models.server import Server
from arservercontroller.db.session import get_db
from arservercontroller.services.controller import get_server_controller
from arservercontroller.services.creation_manager import get_server_creation_manager
from arservercontroller.services.docker import get_docker_manager
from arservercontroller.services.logger import exception_location, get_logger
from arservercontroller.utils.directories import make_directories

APP_NAME: str = "arservercontroller"

logger: Logger = get_logger(APP_NAME)

config: BaseConfig = get_config()
is_dev = isinstance(config, DevelopmentConfig)

logger.info("Logger initialized, starting app...")

make_directories(logger)


def create_app() -> FastAPI:
    app = FastAPI(
        title=APP_NAME,
        version=config.VERSION,
        lifespan=lifespan,
        docs_url="/docs" if is_dev else None,
        redoc_url=None,
        debug=is_dev,
    )

    @app.exception_handler(Exception)
    def unhandled_exception_handler(_req: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled application exception", exc_info=exc)
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"},
        )

    @app.exception_handler(AppError)
    def app_error_handler(_req: Request, exc: AppError) -> JSONResponse:
        logger.error(
            f"AppError: {exc!s}", extra={"exception_location": exception_location(exc)}
        )
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.exception_handler(ContainerNotFoundError)
    def server_not_found_error_handler(
        _req: Request, exc: ServerNotFoundError
    ) -> JSONResponse:
        logger.error(
            f"{exc!s} {f'(server_id={exc.server_id})' if exc.server_id else ''}",
            extra={"exception_location": exception_location(exc)},
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": str(exc), "serverId": exc.server_id},
        )

    @app.exception_handler(ContainerNotFoundError)
    def container_not_found_error_handler(
        _req: Request, exc: ContainerNotFoundError
    ) -> JSONResponse:
        logger.error(
            f"{exc!s} {f'(container_id={exc.container_id})' if exc.container_id else ''}",
            extra={"exception_location": exception_location(exc)},
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": str(exc), "containerId": exc.container_id},
        )

    @app.exception_handler(AgentHTTPError)
    def agent_http_error_handler(_req: Request, exc: AgentHTTPError) -> JSONResponse:
        logger.error(exc, extra={"exception_location": exception_location(exc)})
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "detail": str(exc),
                "request": {
                    "method": exc.request.method,
                    "url": str(exc.request.url),
                },
                "response": {
                    "statusCode": exc.response.status_code,
                    "elapsedMs": exc.response.elapsed.microseconds,
                },
            },
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.CORS_ORIGINS,
        allow_credentials=config.CORS_ALLOW_CREDS,
        allow_methods=config.CORS_METHODS,
        allow_headers=config.CORS_HEADERS,
    )

    if not is_dev:
        app.frontend("/", directory=config.FRONTEND_DIST_DIR)

    @app.get("/health")
    async def healthcheck() -> str:
        return "OK"

    app.include_router(router=server_router, prefix=config.API_V1_STR)

    return app


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = next(get_db())
    docker_client = get_docker_client()
    docker_manager = get_docker_manager(docker_client)
    server_controller = get_server_controller(
        db, docker_client, docker_manager, get_server_creation_manager(docker_manager)
    )

    network = docker_manager.get_or_create_agent_network()
    if network:
        logger.info("Created agent network.")

    # start servers that weren't properly closed because the docker host killed them by turning off or by crashing
    servers = db.query(Server).all()
    for server in servers:
        if server_controller.is_server_running(server):
            continue

        try:
            result = await server_controller.start(server)
            if result.is_err():
                raise result.error()

        except AppError as e:
            logger.exception(f"Error trying to start server '{server.id}'", exc_info=e)
            continue

    db.close()
    yield


app: FastAPI = create_app()

logger.info("App started.")
