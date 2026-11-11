import uvicorn

from .node_config import NodeConfig


if __name__ == '__main__':
    config = NodeConfig.load()
    uvicorn.run('wingman.app:create_app', factory=True, host=config.bind,
                port=config.port, log_level='warning')
