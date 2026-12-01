from pathlib import Path
import shutil

import json

from wingman.config import NodeConfig


def config_for(root, node_id='node-a', host_name=None, nodes=None, **changes):
    root.mkdir(parents=True, exist_ok=True)
    frontend = root / 'frontend'
    shutil.copytree(Path(__file__).parents[2] / 'frontend/src', frontend, dirs_exist_ok=True)
    network = root / 'network.json'
    network.write_text(json.dumps(dict(network_id='default', task_url='http://127.0.0.1:57262',
        nodes=nodes or [dict(node_id=node_id, host_name=host_name or node_id, url='http://127.0.0.1:57261')])))
    values = dict(node_id=node_id, bind='127.0.0.1', port=57261, network_file=str(network),
        frontend=str(frontend), database=str(root / 'db/node.sqlite'), lock_file=str(root / 'files/service.lock'),
        files=str(root / 'files'), tmp=str(root / 'tmp'), logs=str(root / 'logs'),
        workspace=str(root / 'projects'), coordinator_workspace=str(root / 'files/butler'),
        runtime_dir=str(root / 'runtimes'), memory_database=str(root / 'db/memory.sqlite'))
    values.update({k: str(v) if hasattr(v, '__fspath__') else v for k,v in changes.items()})
    file = root / 'node.json'
    file.write_text(json.dumps(values))
    return NodeConfig.load(file)
