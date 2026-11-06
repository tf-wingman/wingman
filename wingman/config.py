from dataclasses import dataclass, field
from pathlib import Path
import json
import os
import pwd
from .hosts import Host

SOURCE = Path(__file__).resolve().parents[1]
TELEGRAM_OPERATOR = 'telegram_operator'


@dataclass
class Config:
    root: Path
    token: str = ""
    username: str = ""
    codex_bin: str = "codex"
    model: str | None = None
    concurrency: int = 6
    audit_seconds: int = 300
    telegram: bool = True
    agents: bool = True
    hosts: dict[str, Host] = field(default_factory=dict)
    default_project_host: str = 'mac'
    host_retry_seconds: float = 5
    host_retry_max_seconds: float = 60
    host_heartbeat_seconds: float = 30

    @classmethod
    def load(cls):
        values = {}
        secret = SOURCE / '.secret'
        if secret.exists():
            for line in secret.read_text().splitlines():
                if '=' in line and not line.startswith('#'):
                    key, value = line.split('=', 1)
                    values[key] = value
        values.update(os.environ)
        root = Path(values.get('WINGMAN_ROOT', '~/neuralForge/wingman')).expanduser().resolve()
        host_file = Path(values.get('WINGMAN_HOSTS_FILE', str(SOURCE / 'hosts.local.json'))).expanduser()
        settings = json.loads(host_file.read_text()) if host_file.exists() else {}
        hosts = {name: Host(id=name, **data) for name, data in settings.get('hosts', {}).items()}
        if 'mac' not in hosts and hosts:
            raise ValueError('The local coordinator entry mac is required')
        if not hosts:
            account = pwd.getpwuid(os.geteuid())
            work = Path(account.pw_dir) / 'workspace/wingman-projects'
            hosts['mac'] = Host('mac', str(work), 2, account=account.pw_name)
        if hosts['mac'].ssh_target:
            raise ValueError('The coordinator must be local')
        default_host = values.get('WINGMAN_DEFAULT_PROJECT_HOST', settings.get('default_project_host', 'mac'))
        if hosts and default_host not in hosts:
            raise ValueError('Default project host is not configured')
        return cls(
            root=root,
            token=values.get('TELEGRAM_BOT_TOKEN', ''),
            username=TELEGRAM_OPERATOR,
            codex_bin=values.get('CODEX_BIN', 'codex'),
            model=values.get('WINGMAN_MODEL') or None,
            concurrency=int(values.get('WINGMAN_CONCURRENCY', '8')),
            audit_seconds=int(values.get('WINGMAN_AUDIT_SECONDS', '300')),
            telegram=values.get('WINGMAN_TELEGRAM', '1') == '1',
            agents=values.get('WINGMAN_AGENTS', '1') == '1',
            hosts=hosts, default_project_host=default_host,
            host_retry_seconds=max(1, float(values.get('WINGMAN_HOST_RETRY_SECONDS', '5'))),
            host_retry_max_seconds=max(1, float(values.get('WINGMAN_HOST_RETRY_MAX_SECONDS', '60'))),
            host_heartbeat_seconds=max(1, float(values.get('WINGMAN_HOST_HEARTBEAT_SECONDS', '30'))),
        )
