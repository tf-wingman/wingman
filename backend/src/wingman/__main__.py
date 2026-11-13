"""Run one Wingman node using Python and an explicit configuration."""
import argparse

import uvicorn

from wingman.api.app import create_app
from wingman.config import NodeConfig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', help='Node JSON configuration file')
    args = parser.parse_args()
    try:
        config = NodeConfig.load(args.config)
    except ValueError as exc:
        parser.error(str(exc))
    uvicorn.run(create_app(config), host=config.bind, port=config.port, log_level='warning')


if __name__ == '__main__':
    main()
