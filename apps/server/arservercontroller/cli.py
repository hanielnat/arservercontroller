import argparse

import uvicorn


def main() -> int:
    parser = argparse.ArgumentParser(prog="arservercontroller")
    parser.add_argument("--serve", action="store_true", help="Run the web server")
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host address to bind the server to",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port number to listen on",
    )
    parsed = parser.parse_args()

    if not parsed.serve:
        parser.print_help()
        return 0

    uvicorn.run("arservercontroller.main:app", host=parsed.host, port=parsed.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
