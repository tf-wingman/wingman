"""Read private key=value configuration without shell evaluation or logging."""
import shlex


def read_secrets(path):
    values = {}
    if path is None:
        return values
    for number, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        key, separator, value = line.removeprefix('export ').partition('=')
        if not separator or not key.strip().replace('_', '').isalnum():
            raise ValueError(f'Invalid secret configuration at line {number}')
        parts = shlex.split(value, comments=True)
        values[key.strip()] = ' '.join(parts)
    return values
