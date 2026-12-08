import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from rich.console import Console
from rich.logging import RichHandler
from rich.theme import Theme

from arservercontroller.core.config import get_config, get_directories


def exception_location(exc: Exception) -> str:
    tb = exc.__traceback__
    if tb is None:
        return ""

    while tb.tb_next is not None:
        tb = tb.tb_next

    frame = tb.tb_frame
    module: str = frame.f_globals.get("__name__", "<unknown>")
    if module != "<unknown>":
        module = module.partition(".")[2]

    return f"{module}.{frame.f_code.co_name}:{tb.tb_lineno}"


def get_logger(name: str | None = None) -> logging.Logger:
    """Get the logger instance for the ARServerController project.
    Args:
        name: (Optional[str], optional): Is the name of the logger module to display.

    Returns:
        logging.Logger: The logger instance to use for logging.
    """
    is_dev = get_config().ENVIRONMENT == "development"
    level = logging.DEBUG if is_dev else logging.INFO
    logger = logging.getLogger(name)
    logger.propagate = False
    logger.setLevel(level)

    logs_dir = get_directories().LOGS_DIR
    log_file_path = logs_dir / "arservercontroller.log"

    if not logs_dir.exists():
        Path.mkdir(logs_dir, parents=True, exist_ok=True)

    file_handler = RotatingFileHandler(
        filename=log_file_path,
        maxBytes=1024 * 512,
        backupCount=10,
    )
    file_handler.setLevel(logging.DEBUG)

    console = Console(
        theme=Theme(
            {
                "logging.level.info": "blue bold",
                "logging.level.warning": "yellow bold",
                "logging.level.error": "red bold",
                "logging.level.debug": "green bold",
            }
        )
    )

    rich_handler = RichHandler(
        level,
        rich_tracebacks=is_dev,
        tracebacks_show_locals=False,
        markup=True,
        show_path=False,
        show_level=True,
        console=console,
    )

    rich_formatter = logging.Formatter(
        fmt="%(exception_location)s  [bold]%(name)s[/bold]:  %(message)s",
        datefmt="%H:%M:%S",
        defaults={"exception_location": ""},
    )

    file_formatter = logging.Formatter(
        fmt="%(asctime)s:%(msecs)d %(levelname)s\t%(exception_location)s  %(name)s:  %(message)s",
        datefmt="%H:%M:%S",
        defaults={"exception_location": ""},
    )

    for logger_name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        uvicorn_loggers = logging.getLogger(logger_name)

        uvicorn_loggers.handlers = []
        uvicorn_loggers.propagate = False
        uvicorn_loggers.addHandler(rich_handler)
        uvicorn_loggers.setLevel(level)

    file_handler.setFormatter(file_formatter)
    rich_handler.setFormatter(rich_formatter)

    logger.addHandler(file_handler)
    logger.addHandler(rich_handler)

    return logger
