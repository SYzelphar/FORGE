"""Run pytest (generated or existing tests) and dependency installation inside the Docker sandbox.

Directory layout on the host (all under data/sandbox/<repo_id>/):
    tests/<generated_test_id>/<file>.py   generated test file (mounted read-only at /workspace/forge_tests)
    runs/<run_id>/out/                    writable output dir (junit.xml)    -> /workspace/out
    deps/                                 installed dependencies (opt-in)    -> /workspace/deps (read-only in test runs)
    deps_request/requirements.txt         sanitised requirement list         -> /workspace/req
The repository snapshot is always mounted read-only at /workspace/repo. FORGE never writes into it,
so generated tests can never overwrite the repository's own test files.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.execution.docker_runner import DataVolume, Mount, SandboxLimits, build_run_command, run_container
from app.execution.junit import parse_junit

REQUIREMENT_FILES = ("requirements.txt", "requirements-dev.txt", "requirements-test.txt", "requirements_test.txt")
OPTIONAL_GROUPS = ("test", "tests", "testing", "dev")
# A plain PyPI requirement: name, optional extras, optional version specifiers / markers. No URLs,
# paths, VCS links or pip options (-e, -r, --index-url ...) — those could pull code from anywhere.
_REQUIREMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,._ -]+\])?\s*([<>=!~;].*)?$")

PYTEST_EXIT_MEANING = {
    0: "all tests passed",
    1: "some tests failed",
    2: "test execution was interrupted",
    3: "internal pytest error",
    4: "pytest usage error",
    5: "no tests were collected",
}


@dataclass
class RunOutcome:
    status: str  # passed | failed | error | timeout
    exit_code: int | None
    summary: dict[str, Any]
    cases: list[dict[str, Any]]
    stdout: str
    stderr: str
    command: list[str]
    sandbox: dict[str, Any] = field(default_factory=dict)


def limits_from(settings: Settings, timeout: int | None = None) -> SandboxLimits:
    return SandboxLimits(settings.exec_memory, settings.exec_cpus, settings.exec_pids_limit, timeout or settings.exec_timeout_seconds)


def data_volume(settings: Settings) -> DataVolume | None:
    """The data volume to mount from when FORGE runs inside a container (ADR-026), else None."""
    return DataVolume(settings.sandbox_data_volume, settings.data_dir) if settings.sandbox_data_volume else None


def _python_path(sys_path_roots: list[str], with_deps: bool) -> str:
    entries = ["/workspace/repo"] + [f"/workspace/repo/{root}" for root in sys_path_roots if root]
    if with_deps:
        entries.append("/workspace/deps")
    seen: list[str] = []
    for entry in entries:
        if entry not in seen:
            seen.append(entry)
    return ":".join(seen)


def run_pytest(
    *,
    settings: Settings,
    run_id: str,
    repo_src: Path,
    work_dir: Path,
    target: str,
    tests_dir: Path | None,
    sys_path_roots: list[str],
    deps_dir: Path | None,
) -> RunOutcome:
    """`target` is a container path, e.g. /workspace/forge_tests/test_x.py or /workspace/repo/tests/test_y.py."""
    out_dir = work_dir / "runs" / run_id / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    mounts = [Mount(repo_src, "/workspace/repo"), Mount(out_dir, "/workspace/out", read_only=False)]
    rootdir = "/workspace/repo"
    if tests_dir is not None:
        mounts.append(Mount(tests_dir, "/workspace/forge_tests"))
        rootdir = "/workspace/forge_tests"  # generated tests do not pick up the repo's pytest config/conftest
    with_deps = deps_dir is not None and deps_dir.is_dir() and any(deps_dir.iterdir())
    if with_deps:
        mounts.append(Mount(deps_dir, "/workspace/deps"))
    container = f"forge-run-{run_id}"
    command = build_run_command(
        container_name=container,
        image=settings.runner_image,
        mounts=mounts,
        workdir="/workspace/repo",
        env={
            "PYTHONPATH": _python_path(sys_path_roots, with_deps),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONHASHSEED": "0",
            "HOME": "/tmp",
        },
        command=[
            "python", "-m", "pytest", target, "-q", "-rA",
            "-p", "no:cacheprovider",
            "--rootdir", rootdir,
            "--junitxml=/workspace/out/junit.xml",
        ],
        limits=limits_from(settings),
        volume=data_volume(settings),
    )
    result = run_container(command, container_name=container, timeout_seconds=settings.exec_timeout_seconds)
    summary, cases = parse_junit(out_dir / "junit.xml")
    if result.timed_out:
        status = "timeout"
    elif result.exit_code == 0:
        status = "passed"
    elif result.exit_code == 1:
        status = "failed"
    else:
        status = "error"
    summary = {
        **summary,
        # NOTE: not `exit_code or -1` — exit code 0 (all passed) is falsy and was reported as "unexpected".
        "exit_meaning": "timed out and was killed" if result.timed_out
        else PYTEST_EXIT_MEANING.get(result.exit_code if result.exit_code is not None else -1, "unexpected exit code"),
        "wall_time_s": result.duration_s,
        "dependencies_mounted": with_deps,
    }
    return RunOutcome(status, result.exit_code, summary, cases, result.stdout, result.stderr, command,
                      {"network": "none", "memory": settings.exec_memory, "cpus": settings.exec_cpus,
                       "pids_limit": settings.exec_pids_limit, "timeout_s": settings.exec_timeout_seconds,
                       "image": settings.runner_image})


def collect_requirements(repo_src: Path) -> tuple[list[str], list[str]]:
    """Read requirement files / pyproject dependencies. Returns (accepted, rejected-with-reason)."""
    raw: list[str] = []
    for name in REQUIREMENT_FILES:
        path = repo_src / name
        if path.is_file():
            raw += path.read_text(encoding="utf-8", errors="replace").splitlines()
    pyproject = repo_src / "pyproject.toml"
    if pyproject.is_file():
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8", errors="replace"))
        except tomllib.TOMLDecodeError:
            data = {}
        project = data.get("project", {})
        raw += list(project.get("dependencies", []))
        for group, deps in project.get("optional-dependencies", {}).items():
            if group in OPTIONAL_GROUPS:
                raw += list(deps)
    accepted, rejected = [], []
    for line in raw:
        requirement = line.split("#", 1)[0].strip()
        if not requirement:
            continue
        if _REQUIREMENT_RE.match(requirement) and "://" not in requirement and requirement not in accepted:
            accepted.append(requirement)
        else:
            rejected.append(f"{requirement} (only plain PyPI requirements are installed)")
    return accepted, rejected


def install_dependencies(*, settings: Settings, run_id: str, work_dir: Path, requirements: list[str]) -> RunOutcome:
    """The only sandbox step with network access: install wheels (never build sdists) into deps/."""
    request_dir = work_dir / "deps_request"
    request_dir.mkdir(parents=True, exist_ok=True)
    (request_dir / "requirements.txt").write_text("\n".join(requirements) + "\n", encoding="utf-8")
    deps_dir = work_dir / "deps"
    deps_dir.mkdir(parents=True, exist_ok=True)
    container = f"forge-deps-{run_id}"
    command = build_run_command(
        container_name=container,
        image=settings.runner_image,
        mounts=[Mount(request_dir, "/workspace/req"), Mount(deps_dir, "/workspace/deps", read_only=False)],
        workdir="/workspace",
        env={"HOME": "/tmp", "PIP_DISABLE_PIP_VERSION_CHECK": "1"},
        command=[
            "python", "-m", "pip", "install", "--no-cache-dir",
            "--only-binary=:all:",  # WHY: wheels only — building an sdist executes arbitrary setup code
            "--target", "/workspace/deps", "-r", "/workspace/req/requirements.txt",
        ],
        limits=limits_from(settings, settings.deps_install_timeout_seconds),
        network="bridge",
        volume=data_volume(settings),
    )
    result = run_container(command, container_name=container, timeout_seconds=settings.deps_install_timeout_seconds)
    status = "timeout" if result.timed_out else ("passed" if result.exit_code == 0 else "error")
    return RunOutcome(status, result.exit_code, {"requirements": requirements, "wall_time_s": result.duration_s},
                      [], result.stdout, result.stderr, command, {"network": "bridge (install only)"})
