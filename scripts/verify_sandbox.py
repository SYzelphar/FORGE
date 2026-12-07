"""Check the Docker sandbox's isolation live, through FORGE's own execution path.

    backend\\.venv\\Scripts\\python.exe scripts\\verify_sandbox.py            # isolation + timeout probes
    backend\\.venv\\Scripts\\python.exe scripts\\verify_sandbox.py --control  # plus the negative control

1. Isolation probe (scripts/sandbox_probe/isolation_probe.py), run with app.execution.sandbox.run_pytest
   exactly as a generated test is run. Each of its tests passes only if the sandbox blocks the action:
   network, DNS, writes to the repository or root filesystem, root user, capabilities, privilege
   escalation, executing from /tmp, or missing memory / pid limits.
2. Timeout probe: a test that sleeps past a short limit must be killed and its container removed.
3. --control: the isolation probe again under Docker's defaults (root, writable, no limits; network still
   disabled so nothing leaves the machine). Its non-network tests must FAIL there, which shows the probe
   detects missing hardening instead of passing regardless.

Needs Docker and the runner image (docker build -t forge-runner:py312 -f docker/runner.Dockerfile docker).
Exit code 0 only if every expectation held.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

import _bootstrap  # noqa: F401

from app.core.config import Settings, get_settings
from app.execution import sandbox
from app.execution.docker_runner import docker_status, image_present
from app.execution.junit import parse_junit

PROBE_DIR = Path(__file__).resolve().parent / "sandbox_probe"
NETWORK_PROBES = {"test_no_outbound_network", "test_no_dns", "test_only_loopback_interface"}


def run_probe(settings: Settings, work: Path, name: str) -> sandbox.RunOutcome:
    repo = work / f"{name}_repo"
    repo.mkdir()
    (repo / "README.md").write_text("probe repository\n")
    return sandbox.run_pytest(
        settings=settings, run_id=f"probe-{name}", repo_src=repo, work_dir=work,
        target=f"/workspace/forge_tests/{name}_probe.py", tests_dir=PROBE_DIR, sys_path_roots=[""], deps_dir=None,
    )


def run_control(settings: Settings, work: Path) -> list[dict]:
    """Same probe file, Docker defaults: deliberately NOT FORGE's command builder."""
    repo, out = work / "control_repo", work / "control_out"
    repo.mkdir()
    out.mkdir()
    command = [
        "docker", "run", "--rm", "--network", "none", "--user", "0",
        "--mount", f"type=bind,source={repo},target=/workspace/repo",
        "--mount", f"type=bind,source={out},target=/workspace/out",
        "--mount", f"type=bind,source={PROBE_DIR},target=/workspace/forge_tests,readonly",
        "--workdir", "/workspace/repo", settings.runner_image,
        "python", "-m", "pytest", "/workspace/forge_tests/isolation_probe.py", "-q", "-p", "no:cacheprovider",
        "--rootdir", "/workspace/forge_tests", "--junitxml=/workspace/out/junit.xml",
    ]
    subprocess.run(command, capture_output=True, text=True, timeout=180, check=False)
    return parse_junit(out / "junit.xml")[1]


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the Docker sandbox's isolation live.")
    parser.add_argument("--control", action="store_true", help="also run the probe without hardening (negative control)")
    parser.add_argument("--timeout", type=int, default=10, help="time limit for the timeout probe, in seconds")
    args = parser.parse_args()

    settings = get_settings()
    status = docker_status()
    if not status["available"]:
        print(f"Docker is not available: {status['error']}")
        return 2
    if not image_present(settings.runner_image):
        print(f"Runner image {settings.runner_image} is missing: docker build -t {settings.runner_image} -f docker/runner.Dockerfile docker")
        return 2
    print(f"Docker {status['server_version']}, image {settings.runner_image}")
    results: list[bool] = []

    with tempfile.TemporaryDirectory(prefix="forge-sandbox-probe-") as tmp:
        work = Path(tmp)

        iso = run_probe(settings, work, "isolation")
        print(f"\n[1] isolation probe: {iso.status}, {iso.summary.get('passed', 0)}/{len(iso.cases)} blocked "
              f"(wall {iso.summary.get('wall_time_s')} s)")
        for case in iso.cases:
            print(f"    {case['outcome']:7} {case['name']}")
        results.append(iso.status == "passed" and len(iso.cases) > 0)

        short = settings.model_copy(update={"exec_timeout_seconds": args.timeout})
        slow = run_probe(short, work, "timeout")
        leftover = subprocess.run(["docker", "ps", "-aq", "--filter", "name=forge-run-probe-timeout"],
                                  capture_output=True, text=True, check=False).stdout.strip()
        print(f"\n[2] timeout probe (limit {args.timeout} s): {slow.status} after {slow.summary.get('wall_time_s')} s; "
              f"container left behind: {'YES' if leftover else 'no'}")
        results.append(slow.status == "timeout" and not leftover)

        if args.control:
            cases = run_control(settings, work)
            failed = {c["name"] for c in cases if c["outcome"] != "passed"}
            expected = {c["name"] for c in cases} - NETWORK_PROBES
            print(f"\n[3] control (Docker defaults, network still off): {len(failed)}/{len(cases)} probes fail")
            for case in cases:
                print(f"    {case['outcome']:7} {case['name']}")
            results.append(bool(cases) and failed == expected)

    ok = all(results)
    print("\nRESULT:", "every expectation held" if ok else "SOME EXPECTATIONS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
