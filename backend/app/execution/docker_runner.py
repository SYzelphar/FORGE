"""Docker sandbox for running untrusted code (ADR-014).

The container command is built from a fixed list of flags — nothing in it comes from model output.
Isolation applied to every run:
    --network none                no network (dependency installation is the only exception, see sandbox.py)
    --memory / --memory-swap      hard memory cap, no swap beyond it
    --cpus, --pids-limit          CPU share and fork-bomb protection
    --read-only + --tmpfs /tmp    immutable root filesystem; scratch space in RAM only (noexec)
    --cap-drop ALL                no Linux capabilities
    --security-opt no-new-privileges, --user 10001   unprivileged, cannot escalate
    repository mounted read-only; only an output directory is writable
A host-side timeout kills the container if it runs too long.
Limitations: containers share the host kernel (weaker than a VM); see docs/ARCHITECTURE.md#security.
"""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import UnsafeInputError

MAX_CAPTURE_CHARS = 200_000
SANDBOX_UID = "10001:10001"


@dataclass(frozen=True)
class Mount:
    source: Path
    target: str
    read_only: bool = True


@dataclass(frozen=True)
class DataVolume:
    """FORGE's data directory as a named Docker volume (FORGE itself running in a container, ADR-026).

    The Docker daemon resolves bind-mount paths on the HOST, where FORGE's container paths do not exist.
    So a mount under `data_dir` becomes a mount of that sub-folder of the volume (`volume-subpath`,
    Docker Engine 26+), and anything outside `data_dir` cannot be mounted at all.
    """

    name: str
    data_dir: Path


@dataclass(frozen=True)
class SandboxLimits:
    memory: str
    cpus: float
    pids: int
    timeout_seconds: int


@dataclass
class ContainerResult:
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    duration_s: float


def docker_status(timeout: int = 10) -> dict:
    """Is the Docker CLI installed and the daemon reachable?"""
    try:
        completed = subprocess.run(
            ["docker", "version", "--format", "{{.Server.Version}}"],
            capture_output=True, text=True, timeout=timeout, check=False,
        )
    except FileNotFoundError:
        return {"available": False, "server_version": None, "error": "Docker CLI not found on PATH."}
    except subprocess.TimeoutExpired:
        return {"available": False, "server_version": None, "error": "Docker did not respond (is Docker Desktop running?)."}
    if completed.returncode != 0:
        message = (completed.stderr.strip().splitlines() or ["Docker daemon not reachable."])[-1]
        return {"available": False, "server_version": None, "error": message}
    return {"available": True, "server_version": completed.stdout.strip(), "error": None}


def image_present(image: str) -> bool:
    try:
        completed = subprocess.run(["docker", "image", "inspect", image], capture_output=True, timeout=15, check=False)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0


def _mount_arg(mount: Mount, volume: DataVolume | None = None) -> str:
    source = str(mount.source.resolve())
    if volume is not None:
        try:
            subpath = mount.source.resolve().relative_to(volume.data_dir.resolve()).as_posix()
        except ValueError:
            raise UnsafeInputError(f"With the data volume in use, only paths under the data directory can be mounted: {source}") from None
        source = subpath
    if "," in source or "=" in source:
        # --mount uses comma-separated key=value pairs; such paths would be ambiguous.
        raise UnsafeInputError(f"Sandbox mount path contains ',' or '=': {source}")
    if volume is not None:
        arg = f"type=volume,source={volume.name},target={mount.target},volume-subpath={source}"
    else:
        arg = f"type=bind,source={source},target={mount.target}"
    return arg + (",readonly" if mount.read_only else "")


def build_run_command(
    *,
    container_name: str,
    image: str,
    mounts: list[Mount],
    workdir: str,
    env: dict[str, str],
    command: list[str],
    limits: SandboxLimits,
    network: str = "none",
    volume: DataVolume | None = None,
) -> list[str]:
    args = [
        "docker", "run", "--rm",
        "--name", container_name,
        "--network", network,
        "--memory", limits.memory,
        "--memory-swap", limits.memory,
        "--cpus", str(limits.cpus),
        "--pids-limit", str(limits.pids),
        "--read-only",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=128m",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--user", SANDBOX_UID,
        "--workdir", workdir,
    ]
    for mount in mounts:
        args += ["--mount", _mount_arg(mount, volume)]
    for key, value in sorted(env.items()):
        args += ["--env", f"{key}={value}"]
    return args + [image, *command]


def _truncate(text: str) -> str:
    if len(text) <= MAX_CAPTURE_CHARS:
        return text
    return text[:MAX_CAPTURE_CHARS] + f"\n... [output truncated, {len(text) - MAX_CAPTURE_CHARS} more characters]"


def run_container(args: list[str], *, container_name: str, timeout_seconds: int) -> ContainerResult:
    started = time.perf_counter()
    try:
        completed = subprocess.run(args, capture_output=True, text=True, timeout=timeout_seconds, check=False,
                                   encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired as exc:
        subprocess.run(["docker", "kill", container_name], capture_output=True, timeout=30, check=False)
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return ContainerResult(None, _truncate(stdout), _truncate(stderr), True, round(time.perf_counter() - started, 2))
    return ContainerResult(
        completed.returncode, _truncate(completed.stdout), _truncate(completed.stderr), False,
        round(time.perf_counter() - started, 2),
    )
