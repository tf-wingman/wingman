import argparse
from pathlib import Path

import uvicorn

from wingman.app import create_app
from wingman.config import Settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Wingman backend.")
    parser.add_argument("--config", required=True, type=Path, help="Path to the TOML configuration")
    arguments = parser.parse_args()
    try:
        settings = Settings.load(arguments.config)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
