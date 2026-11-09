from dataclasses import dataclass, field, replace
from pathlib import Path
import json
import os
import pwd
from .hosts import Host
from .settings import LIMITS, read_settings, validate_settings

SOURCE = Path(__file__).resolve().parents[1]


@dataclass
class Config:
    root: Path
    token: str = field(default='', repr=False)
    username: str = field(default='', repr=False)
    codex_bin: str = "codex"
    opencode_bin: str = "opencode"
    agent_runtimes: dict = field(default_factory=dict)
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
    maintenance_repo: Path | None = None
    maintenance_host: str | None = None
    maintenance_python: str | None = None
    maintenance_readable_roots: tuple[str, ...] = ()
    maintenance_require_bootstrap: bool = False
    reasoning_effort: str | None = None
    audio_backend: str = 'openai'
    openai_api_key: str = field(default='', repr=False)
    openai_credential_reference: str = ''
    openai_credential_file: str = field(default='', repr=False)
    audio_acceptance: str = ''
    openai_transcription_model: str = 'whisper-1'
    whisper_bin: str = "whisper-cli"
    whisper_model: str | None = None
    restart_directory: Path | None = None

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
        _, reviewed = read_settings(SOURCE)
        overrides = validate_settings(reviewed.get('settings', {}), hosts)
        activation_file = SOURCE / '.local/audio-activation.json'
        activation = validate_settings(json.loads(activation_file.read_text()) if activation_file.exists() else {}, hosts)
        audio_settings = {**activation, **overrides}
        for host, capacity in overrides.get('host_capacities', {}).items():
            hosts[host] = replace(hosts[host], capacity=capacity)
        for key in LIMITS:
            env_key = 'WINGMAN_' + key.upper()
            if key in overrides and env_key not in os.environ:
                values[env_key] = str(overrides[key])
        default_host = os.environ.get('WINGMAN_DEFAULT_PROJECT_HOST',
                                     overrides.get('default_project_host', values.get('WINGMAN_DEFAULT_PROJECT_HOST',
                                     settings.get('default_project_host', 'mac'))))
        if hosts and default_host not in hosts:
            raise ValueError('Default project host is not configured')
        return cls(
            root=root,
            audio_backend=values.get('WINGMAN_AUDIO_BACKEND', 'openai'),
            openai_api_key=values.get('OPENAI_API_KEY', ''),
            openai_credential_reference=audio_settings.get('openai_credential_reference', ''),
            openai_credential_file=values.get('WINGMAN_OPENAI_CREDENTIAL_FILE', ''),
            audio_acceptance=audio_settings.get('audio_acceptance', ''),
            openai_transcription_model=values.get('WINGMAN_OPENAI_TRANSCRIPTION_MODEL', 'whisper-1'),
            whisper_bin=values.get("WINGMAN_WHISPER_BIN", "whisper-cli"),
            whisper_model=values.get("WINGMAN_WHISPER_MODEL") or None,
            token=values.get('TELEGRAM_BOT_TOKEN', ''),
            username=values.get('TELEGRAM_ALLOWED_USERNAME', '').strip().removeprefix('@'),
            codex_bin=values.get('CODEX_BIN', 'codex'),
            opencode_bin=values.get('OPENCODE_BIN', 'opencode'),
            agent_runtimes=validate_agent_runtimes(settings.get('agent_runtimes', {})),
            model=values.get('WINGMAN_MODEL') or None,
            reasoning_effort=values.get('WINGMAN_REASONING_EFFORT') or None,
            restart_directory=Path(values['WINGMAN_RESTART_DIRECTORY']).expanduser().resolve()
            if values.get('WINGMAN_RESTART_DIRECTORY') else None,
            concurrency=int(values.get('WINGMAN_CONCURRENCY', '8')),
            audit_seconds=int(values.get('WINGMAN_AUDIT_SECONDS', '300')),
            telegram=values.get('WINGMAN_TELEGRAM', '1') == '1',
            agents=values.get('WINGMAN_AGENTS', '1') == '1',
            hosts=hosts, default_project_host=default_host,
            host_retry_seconds=max(1, float(values.get('WINGMAN_HOST_RETRY_SECONDS', '5'))),
            host_retry_max_seconds=max(1, float(values.get('WINGMAN_HOST_RETRY_MAX_SECONDS', '60'))),
            host_heartbeat_seconds=max(1, float(values.get('WINGMAN_HOST_HEARTBEAT_SECONDS', '30'))),
            maintenance_repo=SOURCE if (SOURCE / '.git').exists() else None,
            maintenance_host=values.get('WINGMAN_MAINTENANCE_HOST', default_host),
            maintenance_python=values.get('WINGMAN_MAINTENANCE_PYTHON'),
            maintenance_readable_roots=tuple(json.loads(values.get('WINGMAN_MAINTENANCE_READ_ROOTS', '[]'))),
            maintenance_require_bootstrap=True,
        )


def validate_agent_runtimes(presets):
    """Nonsecret, explicit selections for named specialists, including future spawns."""
    import re
    from .store import WORKERS
    if not isinstance(presets, dict):
        raise ValueError('agent_runtimes must be a mapping')
    for aid, selection in presets.items():
        parts = aid.split('/')
        if (len(parts) != 3 or parts[1] not in WORKERS
                or not re.fullmatch(r'[a-z][a-z0-9-]{1,47}', parts[0])
                or not re.fullmatch(r'[a-zA-Z0-9-]{1,24}', parts[2])
                or not isinstance(selection, dict)):
            raise ValueError('Invalid named specialist preset')
        if selection.get('engine') == 'opencode':
            if (set(selection) != {'engine', 'model', 'effort'}
                    or not isinstance(selection['model'], str)
                    or not re.fullmatch(r'[^/\s]+/[^/\s]+', selection['model'])
                    or not isinstance(selection['effort'], str) or not selection['effort']):
                raise ValueError('Invalid named OpenCode specialist preset')
        elif selection.get('engine') == 'claude':
            if (set(selection) - {'engine', 'model', 'effort'}
                    or ('model' in selection and (not isinstance(selection['model'], str) or not selection['model'].strip()))
                    or selection.get('effort') is not None):
                raise ValueError('Claude presets accept an optional model; effort is unsupported')
        else:
            raise ValueError('Unknown named specialist engine')
    return presets
