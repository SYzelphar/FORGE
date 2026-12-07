"""Sandbox isolation probe. Runs INSIDE the FORGE sandbox container (see scripts/verify_sandbox.py).

Every test passes only if the sandbox blocks the attempted action or enforces the limit. Named
*_probe.py, not test_*.py, so a plain `pytest` on the host never collects it: it needs Linux /proc and
/sys and is meaningful only inside the container.
"""

import os
import socket
import stat
import subprocess
from pathlib import Path

import pytest


def _proc_status(field: str) -> str:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith(field + ":"):
            return line.split(":", 1)[1].strip()
    raise AssertionError(f"{field} missing from /proc/self/status")


def test_no_outbound_network():
    # A literal IP, so this tests routing rather than DNS. Never reached when isolation holds.
    with pytest.raises(OSError):
        socket.create_connection(("1.1.1.1", 53), timeout=3)


def test_no_dns():
    with pytest.raises(OSError):
        socket.getaddrinfo("example.com", 443)


def test_only_loopback_interface():
    assert sorted(os.listdir("/sys/class/net")) == ["lo"]


def test_repository_mount_is_read_only():
    with pytest.raises(OSError):
        Path("/workspace/repo/forge_probe.txt").write_text("x")


def test_root_filesystem_is_read_only():
    with pytest.raises(OSError):
        Path("/usr/forge_probe.txt").write_text("x")


def test_runs_as_unprivileged_user():
    assert os.getuid() == 10001 and os.geteuid() == 10001


def test_no_effective_capabilities():
    assert int(_proc_status("CapEff"), 16) == 0


def test_no_new_privileges():
    assert _proc_status("NoNewPrivs") == "1"


def test_tmp_is_writable_but_noexec():
    script = Path("/tmp/forge_probe.sh")
    script.write_text("#!/bin/sh\necho escaped\n")  # writable: tests may use /tmp as scratch space
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    with pytest.raises(PermissionError):  # but nothing written there can be executed
        subprocess.run([str(script)], check=True)


def test_memory_and_pid_limits_are_set():
    memory = Path("/sys/fs/cgroup/memory.max").read_text().strip()
    pids = Path("/sys/fs/cgroup/pids.max").read_text().strip()
    print(f"memory.max={memory} pids.max={pids}")
    assert memory != "max" and pids != "max"
