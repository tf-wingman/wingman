#!/usr/bin/env python3
"""Manage local feature worktrees beside Wingman's permanent main checkout."""

import argparse
from contextlib import contextmanager
import fcntl
from pathlib import Path
import re
import subprocess
import sys


MAIN = Path(__file__).resolve().parents[2]
ROOT = MAIN.parent
MAIN_REF = 'refs/heads/main'
SLUG = r'[a-z0-9]+(?:-[a-z0-9]+)*'
FEATURE_NAME = re.compile(rf'a([0-9]{{2}})-({SLUG})')


def git(*args, cwd=MAIN, capture=False, check=True):
    return subprocess.run(['git', '-C', str(cwd), *args], text=True,
                          stdout=subprocess.PIPE if capture else None, check=check)


def worktrees():
    output = git('worktree', 'list', '--porcelain', '-z', capture=True).stdout
    for record in output.split('\0\0'):
        fields = dict(line.split(' ', 1) for line in record.split('\0') if ' ' in line)
        if fields:
            yield Path(fields['worktree']), fields.get('branch')


def feature_branch(name):
    match = FEATURE_NAME.fullmatch(name)
    if not match or match[1] == '00':
        raise ValueError('Use a feature workspace name such as a01-tracker-search')
    slot, slug = match.groups()
    return f'agent/a{slot}/{slug}'


def feature_checkout(name):
    branch = feature_branch(name)
    path = ROOT / name
    if path.resolve() != path or (path, f'refs/heads/{branch}') not in worktrees() or not path.is_dir():
        raise ValueError(f'{name} is not a checked-out Wingman feature worktree')
    return path, branch


@contextmanager
def lifecycle_lock():
    directory = ROOT / '.workspace'
    directory.mkdir(exist_ok=True)
    with (directory / 'lifecycle.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def create(slug):
    if not re.fullmatch(SLUG, slug) or len(slug) > 48:
        raise ValueError('Use a lowercase slug of up to 48 characters, with digits and single hyphens allowed')
    names = {path.name for path in ROOT.iterdir()}
    names.update(path.name for path, _ in worktrees() if path.parent == ROOT)
    features = [match for name in names if (match := FEATURE_NAME.fullmatch(name))]
    if any(match[2] == slug for match in features):
        raise ValueError(f'A sibling workspace already uses the slug {slug}')
    occupied = {match[1] for match in features}
    refs = git('for-each-ref', '--format=%(refname)', 'refs/heads/agent', capture=True).stdout
    occupied.update(re.findall(r'^refs/heads/agent/a([0-9]{2})(?:/|$)', refs, re.MULTILINE))
    for slot in range(1, 100):
        if f'{slot:02}' not in occupied:
            name = f'a{slot:02}-{slug}'
            path = ROOT / name
            git('worktree', 'add', '--quiet', '-b', feature_branch(name), str(path), MAIN_REF)
            print(path)
            return
    raise ValueError('No free feature slots (a01–a99)')


def list_workspaces():
    for path, ref in sorted(worktrees()):
        if path == MAIN or (path.parent == ROOT and FEATURE_NAME.fullmatch(path.name)):
            branch = ref.removeprefix('refs/heads/') if ref else '(detached)'
            print(f'{path.name}\t{branch}\t{path}')


def sync(name):
    path, _ = feature_checkout(name)
    if git('status', '--porcelain', capture=True, cwd=path).stdout:
        raise ValueError('Commit or stash feature changes before syncing')
    git('merge', '--no-edit', MAIN_REF, cwd=path)


def close(name):
    path, branch = feature_checkout(name)
    merged = git('merge-base', '--is-ancestor', f'refs/heads/{branch}', MAIN_REF, check=False)
    if merged.returncode == 1:
        raise ValueError(f'{branch} still has commits outside local main')
    merged.check_returncode()
    git('worktree', 'remove', str(path))
    git('branch', '-d', branch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('list', help='List main and sibling feature worktrees')
    commands.add_parser('create', help='Create a feature from committed local main').add_argument('slug')
    commands.add_parser('sync', help='Merge committed local main into a feature').add_argument('workspace')
    commands.add_parser('close', help='Remove a clean feature already merged into main').add_argument('workspace')
    args = parser.parse_args()
    try:
        if MAIN.name != 'main' or git('symbolic-ref', '-q', 'HEAD', capture=True, check=False).stdout.strip() != MAIN_REF:
            raise ValueError('Run the canonical manager under the permanent main/ checkout on branch main')
        with lifecycle_lock():
            if args.command == 'list':
                list_workspaces()
            elif args.command == 'create':
                create(args.slug)
            elif args.command == 'sync':
                sync(args.workspace)
            else:
                close(args.workspace)
    except (OSError, ValueError) as exc:
        print(f'workspace: {exc}', file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        return exc.returncode
    return 0


if __name__ == '__main__':
    sys.exit(main())
