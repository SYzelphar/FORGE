"""Sandbox command construction, JUnit parsing and requirement filtering (no Docker needed)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from app.core.errors import UnsafeInputError
from app.execution.docker_runner import Mount, SandboxLimits, build_run_command
from app.execution.junit import parse_junit
from app.execution.sandbox import collect_requirements

LIMITS = SandboxLimits(memory="1g", cpus=1.0, pids=256, timeout_seconds=60)


def test_run_command_applies_every_isolation_flag(tmp_path: Path) -> None:
    command = build_run_command(
        container_name="forge-run-1", image="forge-runner:py312",
        mounts=[Mount(tmp_path, "/workspace/repo"), Mount(tmp_path, "/workspace/out", read_only=False)],
        workdir="/workspace/repo", env={"PYTHONPATH": "/workspace/repo"},
        command=["python", "-m", "pytest", "/workspace/forge_tests/t.py"], limits=LIMITS,
    )
    joined = " ".join(command)
    for expected in ("--network none", "--memory 1g", "--memory-swap 1g", "--cpus 1.0", "--pids-limit 256", "--read-only",
                     "--cap-drop ALL", "--security-opt no-new-privileges", "--user 10001:10001", "--rm"):
        assert expected in joined
    assert f"target=/workspace/repo,readonly" in joined
    assert "target=/workspace/out" in joined and "target=/workspace/out,readonly" not in joined
    assert command.index("forge-runner:py312") < command.index("pytest"), "the user command comes after the image"


def test_mount_paths_with_separators_are_rejected(tmp_path: Path) -> None:
    weird = tmp_path / "a,b"
    weird.mkdir()
    with pytest.raises(UnsafeInputError):
        build_run_command(container_name="c", image="i", mounts=[Mount(weird, "/x")], workdir="/", env={}, command=["true"], limits=LIMITS)


def test_junit_parsing_from_a_real_pytest_run(tmp_path: Path) -> None:
    # Our own trivial test file, run with the host's pytest only to produce a genuine JUnit report.
    (tmp_path / "test_sample.py").write_text(
        "import pytest\n\ndef test_ok():\n    assert 1 == 1\n\ndef test_bad():\n    assert 1 == 2\n\n"
        "@pytest.mark.skip(reason='demo')\ndef test_skip():\n    pass\n"
    )
    report = tmp_path / "junit.xml"
    subprocess.run([sys.executable, "-m", "pytest", str(tmp_path / "test_sample.py"), "-q", "-p", "no:cacheprovider",
                    f"--junitxml={report}"], cwd=tmp_path, capture_output=True, check=False)
    summary, cases = parse_junit(report)
    assert summary["tests"] == 3 and summary["passed"] == 1 and summary["failed"] == 1 and summary["skipped"] == 1
    failed = next(c for c in cases if c["outcome"] == "failed")
    assert failed["name"] == "test_bad" and "assert 1 == 2" in failed["message"]


def test_missing_report_is_empty(tmp_path: Path) -> None:
    assert parse_junit(tmp_path / "none.xml") == ({}, [])


def test_requirements_are_filtered_to_plain_pypi_names(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text(
        "flask==3.0.0\nrequests[socks]>=2.0  # comment\n-e git+https://evil.example/x.git\n"
        "--index-url https://evil.example/simple\n./local_pkg\nhttps://evil.example/pkg.whl\n"
    )
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="x"\ndependencies=["pydantic>=2"]\n[project.optional-dependencies]\ntest=["pytest"]\ndocs=["sphinx"]\n'
    )
    accepted, rejected = collect_requirements(tmp_path)
    assert accepted == ["flask==3.0.0", "requests[socks]>=2.0", "pydantic>=2", "pytest"]
    assert len(rejected) == 4 and all("only plain PyPI" in r for r in rejected)
