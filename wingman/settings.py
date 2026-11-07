"""Reviewed, nonsecret installation settings. Host addresses and credentials are operator-managed."""
import hashlib
import json
import os
from pathlib import Path
import tempfile

PROPOSAL = '.wingman-settings.json'
PERSISTED = Path('.local/reviewed-settings.json')
LIMITS = {'concurrency': (1, 128), 'audit_seconds': (10, 86400),
          'host_retry_seconds': (1, 3600), 'host_retry_max_seconds': (1, 86400),
          'host_heartbeat_seconds': (1, 3600)}


def validate_settings(data, host_ids):
    if not isinstance(data, dict) or set(data) - (LIMITS.keys() | {'host_capacities', 'default_project_host', 'openai_credential_reference', 'audio_acceptance'}):
        raise ValueError('Unsupported or private installation setting')
    if 'openai_credential_reference' in data and data['openai_credential_reference'] != 'designcat_ai_openai':
        raise ValueError('Unsupported audio credential reference')
    if 'audio_acceptance' in data and data['audio_acceptance'] != 'M-71a89842edac':
        raise ValueError('Unsupported audio acceptance authorization')
    for key, (low, high) in LIMITS.items():
        if key in data and (type(data[key]) is not int or not low <= data[key] <= high):
            raise ValueError(f'{key} must be an integer in {low}..{high}')
    if 'default_project_host' in data and (not isinstance(data['default_project_host'], str)
                                           or data['default_project_host'] not in host_ids):
        raise ValueError('Default host must already be in the fleet')
    if 'host_capacities' in data:
        caps = data['host_capacities']
        if not isinstance(caps, dict) or any(
                host not in host_ids or type(n) is not int or not 1 <= n <= 128 for host, n in caps.items()):
            raise ValueError('Capacity changes require existing host IDs and integer capacities from 1 to 128')
    return data


def read_settings(repo):
    repo = Path(repo).resolve()
    path = repo / PERSISTED
    if path.resolve() != path:
        raise ValueError('Reviewed settings path cannot be a symlink')
    raw = path.read_bytes() if path.exists() else b'{}'
    envelope = json.loads(raw)
    return hashlib.sha256(raw).hexdigest(), envelope


def apply_settings(repo, baseline, proposed, task_id, host_ids):
    repo = Path(repo).resolve()
    fingerprint, existing = read_settings(repo)
    if existing.get('applied_task') == task_id:
        return
    if fingerprint != baseline:
        raise ValueError('Private Wingman settings changed after review began')
    changes = validate_settings(proposed, host_ids)
    settings = {**existing.get('settings', {}), **changes}
    if 'host_capacities' in changes:
        settings['host_capacities'] = {**existing.get('settings', {}).get('host_capacities', {}), **changes['host_capacities']}
    validate_settings(settings, host_ids)
    path = repo / PERSISTED
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='reviewed-settings-')
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump({'settings': settings, 'applied_task': task_id}, stream, sort_keys=True)
        if read_settings(repo)[0] != baseline:
            raise ValueError('Private Wingman settings changed during publication')
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
