"""User-approved sandboxed execution: generated tests, existing tests, dependency preparation.

Nothing here is triggered by model output. Each run starts from an explicit API call made when the user
clicks "Run" (or "Prepare environment"), and Docker availability is checked before anything is queued.
"""

from __future__ import annotations

import logging
from pathlib import PurePosixPath
from typing import Any

from app.core.config import get_settings
from app.core.errors import NotFoundError, ServiceUnavailableError, ValidationFailedError
from app.core.paths import normalize_relative_path
from app.core.utils import new_id, utc_now
from app.execution.docker_runner import docker_status, image_present
from app.execution.sandbox import collect_requirements, install_dependencies, run_pytest
from app.ingestion.pipeline import repo_source_dir
from app.models import investigation_store as inv_store
from app.models import repository_store as store
from app.models.database import transaction
from app.parsing.import_resolver import ImportResolver
from app.parsing.python_analysis import top_level_names, validate_generated_tests
from app.services import jobs
from app.services.repository_service import require_ready

logger = logging.getLogger(__name__)

BUILD_HINT = "docker build -t {image} -f docker/runner.Dockerfile docker"
CONTAINER_HINT = ("FORGE is running in a container without access to Docker, so tests cannot run. To enable the "
                  "sandbox, start it with compose.sandbox.yaml (see the README; it gives the container the host's "
                  "Docker socket).")


def sandbox_status() -> dict[str, Any]:
    settings = get_settings()
    status = docker_status()
    status["runner_image"] = settings.runner_image
    status["runner_image_present"] = image_present(settings.runner_image) if status["available"] else False
    status["build_command"] = BUILD_HINT.format(image=settings.runner_image)
    status["hint"] = CONTAINER_HINT if (not status["available"] and settings.in_container and not settings.sandbox_data_volume) else None
    return status


def _require_sandbox() -> None:
    status = sandbox_status()
    if not status["available"]:
        raise ServiceUnavailableError(
            "Docker is required for test execution and is not available: " + (status["error"] or "unknown error")
            + ". Install Docker Desktop and make sure `docker info` works. FORGE never runs repository code outside a container.",
            details=status,
        )
    if not status["runner_image_present"]:
        raise ServiceUnavailableError(
            f"The sandbox image {status['runner_image']} is not built yet. Run: {status['build_command']}", details=status
        )


def _work_dir(repo_id: str):
    return get_settings().sandbox_dir / repo_id


# --- generated tests ----------------------------------------------------------------------------


def get_generated_test(test_id: str) -> dict[str, Any]:
    with transaction() as conn:
        test = inv_store.get_generated_test(conn, test_id)
    if test is None:
        raise NotFoundError(f"Generated test {test_id} not found.")
    return test


def update_generated_test(test_id: str, code: str) -> dict[str, Any]:
    """The user may edit generated tests before approving them; edits are re-validated."""
    test = get_generated_test(test_id)
    with transaction() as conn:
        paths = sorted(store.get_file_paths(conn, test["repo_id"]))
    resolver = ImportResolver(paths)
    src = repo_source_dir(test["repo_id"])

    def module_names(name: str) -> set[str] | None:
        candidates = resolver.python_modules.get(name)
        return top_level_names((src / candidates[0]).read_text(encoding="utf-8", errors="replace")) if candidates else None

    validation = validate_generated_tests(code, module_names).to_dict()
    validation["target"] = test["validation"].get("target")
    validation["edited_by_user"] = True
    with transaction() as conn:
        inv_store.update_generated_test(conn, test_id, code, validation)
    return get_generated_test(test_id)


def run_generated_test(test_id: str) -> dict[str, Any]:
    test = get_generated_test(test_id)
    require_ready(test["repo_id"])
    if test["validation"].get("errors"):
        raise ValidationFailedError(
            "This test file failed validation; fix it before running.", details={"errors": test["validation"]["errors"]}
        )
    _require_sandbox()
    run_id = new_id("run")
    with transaction() as conn:
        inv_store.create_test_run(conn, run_id, test["repo_id"], "generated", test["file_name"], test_id)
    jobs.submit("execution", _execute_generated, run_id, test)
    return get_run(run_id)


def _execute_generated(run_id: str, test: dict[str, Any]) -> None:
    settings = get_settings()
    work_dir = _work_dir(test["repo_id"])
    tests_dir = work_dir / "tests" / test["id"]
    tests_dir.mkdir(parents=True, exist_ok=True)
    file_name = PurePosixPath(test["file_name"]).name  # generated name, still never trusted as a path
    (tests_dir / file_name).write_text(test["code"], encoding="utf-8")
    roots = [(test["validation"].get("target") or {}).get("sys_path_root", ""), "src"]
    _execute(run_id, lambda: run_pytest(
        settings=settings, run_id=run_id, repo_src=repo_source_dir(test["repo_id"]), work_dir=work_dir,
        target=f"/workspace/forge_tests/{file_name}", tests_dir=tests_dir, sys_path_roots=roots,
        deps_dir=work_dir / "deps",
    ))


# --- existing tests -----------------------------------------------------------------------------


def run_existing_tests(repo_id: str, path: str) -> dict[str, Any]:
    require_ready(repo_id)
    path = normalize_relative_path(path)
    with transaction() as conn:
        paths = store.get_file_paths(conn, repo_id)
    is_file = path in paths and path.endswith(".py")
    is_dir = any(p.startswith(path.rstrip("/") + "/") and p.endswith(".py") for p in paths)
    if not (is_file or is_dir):
        raise ValidationFailedError(f"{path} is not an indexed Python test file or directory.")
    _require_sandbox()
    run_id = new_id("run")
    with transaction() as conn:
        inv_store.create_test_run(conn, run_id, repo_id, "existing", path, None)
    settings = get_settings()
    work_dir = _work_dir(repo_id)
    jobs.submit("execution", _execute, run_id, lambda: run_pytest(
        settings=settings, run_id=run_id, repo_src=repo_source_dir(repo_id), work_dir=work_dir,
        target=f"/workspace/repo/{path}", tests_dir=None, sys_path_roots=["", "src"], deps_dir=work_dir / "deps",
    ))
    return get_run(run_id)


# --- dependency preparation ---------------------------------------------------------------------


def prepare_environment(repo_id: str) -> dict[str, Any]:
    require_ready(repo_id)
    requirements, rejected = collect_requirements(repo_source_dir(repo_id))
    if not requirements:
        raise ValidationFailedError(
            "No installable requirements found (requirements*.txt or pyproject [project] dependencies).",
            details={"rejected": rejected},
        )
    _require_sandbox()
    run_id = new_id("run")
    with transaction() as conn:
        inv_store.create_test_run(conn, run_id, repo_id, "prepare", f"{len(requirements)} requirements", None)
    settings = get_settings()
    jobs.submit("execution", _execute, run_id, lambda: install_dependencies(
        settings=settings, run_id=run_id, work_dir=_work_dir(repo_id), requirements=requirements,
    ), {"rejected_requirements": rejected})
    return get_run(run_id)


# --- shared -----------------------------------------------------------------------------------


def _execute(run_id: str, action, extra_summary: dict[str, Any] | None = None) -> None:  # type: ignore[no-untyped-def]
    with transaction() as conn:
        inv_store.update_test_run(conn, run_id, status="running")
    try:
        outcome = action()
        summary = {**outcome.summary, "sandbox": outcome.sandbox, **(extra_summary or {})}
        with transaction() as conn:
            inv_store.update_test_run(
                conn, run_id, status=outcome.status, exit_code=outcome.exit_code, summary=summary,
                cases=outcome.cases, stdout=outcome.stdout, stderr=outcome.stderr, command=outcome.command,
                finished_at=utc_now(),
            )
    except Exception as exc:
        logger.exception("Sandbox run %s failed", run_id)
        with transaction() as conn:
            inv_store.update_test_run(conn, run_id, status="error", stderr=f"{type(exc).__name__}: {exc}", finished_at=utc_now())


def get_run(run_id: str) -> dict[str, Any]:
    with transaction() as conn:
        run = inv_store.get_test_run(conn, run_id)
    if run is None:
        raise NotFoundError(f"Test run {run_id} not found.")
    return run


def list_runs(repo_id: str) -> list[dict[str, Any]]:
    with transaction() as conn:
        return inv_store.list_test_runs(conn, repo_id)
