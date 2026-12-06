"""Test-only host process: genuine isolated hostname, SSH daemon and Hangar runtime."""

import signal
import socket
import subprocess
import sys
import time


def main():
    hostname, ssh_server, ssh_config, hangar_server, hangar_config, *workspace_mount = sys.argv[1:]
    socket.sethostname(hostname.encode())
    if workspace_mount:
        if len(workspace_mount) != 2:
            raise ValueError("Workspace isolation requires a source and mount point")
        subprocess.run(["mount", "--bind", *workspace_mount], check=True)
    children = []
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        children.append(subprocess.Popen([ssh_server, "-D", "-e", "-f", ssh_config]))
        children.append(subprocess.Popen([hangar_server, "--config", hangar_config]))
        while not stopping:
            if any(child.poll() is not None for child in children):
                raise RuntimeError("An isolated host service stopped unexpectedly")
            time.sleep(0.05)
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    main()
