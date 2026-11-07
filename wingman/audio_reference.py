"""Service-only credential reference. Never expose file contents or parser errors."""
import json
import os
from pathlib import Path
import pwd
import re
import stat

REFERENCE = 'designcat_ai_openai'
# Relative to the running service account's real workspace, never a remote user's home.
PARTS = ('engineering', 'adjutant', 'designcat', 'main', 'backend', 'conf', 'ai.conf')


def selected_key(lines):
    """Read only api_key in the INI/TOML [ai.openai] section; no interpolation."""
    section = False
    found = None
    for line in lines:
        line = line.strip()
        if line.startswith('['):
            section = line == '[ai.openai]'
            continue
        if not section or not re.match(r'^api_key\s*=', line):
            continue
        if found is not None:
            raise ValueError
        value = line.split('=', 1)[1].strip()
        if value.startswith('"'):
            value = json.loads(value)
        elif value.startswith("'") and value.endswith("'"):
            value = value[1:-1]
        if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_\-]{10,512}', value):
            raise ValueError
        found = value
    if not found:
        raise ValueError
    return found


def load_key(reference):
    """Fail closed, bounded read, no symlink components and no alternate file paths."""
    from .audio import AudioError
    descriptors = []
    try:
        if reference != REFERENCE:
            raise ValueError
        home = Path(pwd.getpwuid(os.geteuid()).pw_dir)
        directory = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        descriptors.append(directory)
        for component in ('workspace', *PARTS[:-1]):
            directory = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            descriptors.append(directory)
        fd = os.open(PARTS[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        descriptors.append(fd)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_size > 65536:
            raise ValueError
        # Process only the selected field; discard all unrelated lines immediately.
        def lines(stream):
            remaining = 65536
            while True:
                line = stream.readline(remaining + 1)
                if not line:
                    return
                remaining -= len(line)
                if remaining < 0:
                    raise ValueError
                yield line.decode('utf-8')
        with os.fdopen(os.dup(fd), 'rb') as stream:
            return selected_key(lines(stream))
    except Exception:
        raise AudioError('credential_reference_unavailable') from None
    finally:
        for fd in reversed(descriptors):
            os.close(fd)
