#!/usr/bin/env python3
"""Manage local feature worktrees beside Wingman's permanent main checkout."""

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from workspace_stack import DevelopmentStack


MAIN = Path(__file__).resolve().parents[2]
ROOT = MAIN.parent
MAIN_REF = 'refs/heads/main'
SLUG = r'[a-z0-9]+(?:-[a-z0-9]+)*'
FEATURE_NAME = re.compile(rf'a([0-9]{{2}})-({SLUG})')
MAIN_LAUNCHER = ROOT / 'wingman.sh'


def installed_main():
    return MAIN_LAUNCHER.is_file() and (MAIN / 'runtime/io.wingman.newman.plist').is_file()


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


def workspace_details():
    for path, ref in sorted(worktrees()):
        if path == MAIN or (path.parent == ROOT and FEATURE_NAME.fullmatch(path.name)):
            branch = ref.removeprefix('refs/heads/') if ref else '(detached)'
            yield {'name': path.name, 'branch': branch, 'path': str(path)}


def list_workspaces(as_json=False):
    entries = list(workspace_details())
    if as_json:
        print(json.dumps(entries))
    else:
        for entry in entries:
            print(f"{entry['name']}\t{entry['branch']}\t{entry['path']}")


def describe(name):
    for entry in workspace_details():
        if entry['name'] == name:
            print(f"{entry['name']}\t{entry['branch']}\t{entry['path']}")
            return
    raise ValueError(f'Unknown workspace: {name}')


def sync(name):
    path, _ = feature_checkout(name)
    if git('status', '--porcelain', capture=True, cwd=path).stdout:
        raise ValueError('Commit or stash feature changes before syncing')
    stack = DevelopmentStack(ROOT, path)
    if stack.pid():
        stack.stop()
    git('merge', '--no-edit', MAIN_REF, cwd=path)


def merge(name):
    path, _ = feature_checkout(name)
    for checkout in (MAIN, path):
        if git('status', '--porcelain', capture=True, cwd=checkout).stdout:
            raise ValueError(f'{checkout.name} must be clean before merging')
    if installed_main():
        if (ROOT / '.workspace/restart/request.json').exists():
            raise ValueError('A reviewed deployment is pending. Let it finish before merging manually')
        running = subprocess.run(['/bin/launchctl', 'print', f'gui/{os.getuid()}/io.wingman.newman'],
                                 capture_output=True).returncode == 0
    else:
        running = DevelopmentStack(ROOT, MAIN).pid() is not None
    if running:
        raise ValueError('Stop main before merging into its checkout')
    commit = git('rev-parse', 'HEAD', cwd=path, capture=True).stdout.strip()
    git('merge', '--ff-only', commit)


def close(name):
    path, branch = feature_checkout(name)
    merged = git('merge-base', '--is-ancestor', f'refs/heads/{branch}', MAIN_REF, check=False)
    if merged.returncode == 1:
        raise ValueError(f'{branch} still has commits outside local main')
    merged.check_returncode()
    if git('status', '--porcelain', capture=True, cwd=path).stdout:
        raise ValueError('Commit or stash feature changes before closing')
    stack = DevelopmentStack(ROOT, path)
    if stack.pid():
        stack.stop()
    git('worktree', 'remove', str(path))
    git('branch', '-d', branch)
    stack.archive()


def runtime(action, name):
    if name == 'main' and installed_main():
        subprocess.run([str(MAIN_LAUNCHER), action], check=True)
        return
    checkout = MAIN if name == 'main' else feature_checkout(name)[0]
    stack = DevelopmentStack(ROOT, checkout)
    if action == 'restart':
        stack.stop()
        stack.start()
    else:
        getattr(stack, action)()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('list', help='List main and sibling feature worktrees').add_argument(
        '--json', action='store_true', help='Output workspace names, branches, and paths as JSON')
    commands.add_parser('describe', help='Show a workspace branch and path').add_argument('workspace')
    commands.add_parser('create', help='Create a feature from committed local main').add_argument('slug')
    commands.add_parser('sync', help='Merge committed local main into a feature').add_argument('workspace')
    commands.add_parser('merge', help='Fast-forward stopped local main to a feature').add_argument('workspace')
    commands.add_parser('close', help='Remove a clean feature already merged into main').add_argument('workspace')
    for action in ('start', 'stop', 'restart', 'status'):
        commands.add_parser(action, help=f'{action.capitalize()} a workspace stack').add_argument('workspace', nargs='?', default='main')
    args = parser.parse_args()
    try:
        if MAIN.name != 'main' or git('symbolic-ref', '-q', 'HEAD', capture=True, check=False).stdout.strip() != MAIN_REF:
            raise ValueError('Run the canonical manager under the permanent main/ checkout on branch main')
        with lifecycle_lock():
            if args.command == 'list':
                list_workspaces(args.json)
            elif args.command == 'describe':
                describe(args.workspace)
            elif args.command == 'create':
                create(args.slug)
            elif args.command == 'sync':
                sync(args.workspace)
            elif args.command == 'merge':
                merge(args.workspace)
            elif args.command == 'close':
                close(args.workspace)
            else:
                runtime(args.command, args.workspace)
    except (OSError, ValueError) as exc:
        print(f'workspace: {exc}', file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        return exc.returncode
    return 0


if __name__ == '__main__':
    sys.exit(main())
