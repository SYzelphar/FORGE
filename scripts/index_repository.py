"""Index a repository from the command line (same pipeline the API runs in the background).

Examples (PowerShell, from the project root):
    backend\\.venv\\Scripts\\python.exe scripts\\index_repository.py --zip data\\eval\\requests-v2.32.3.zip --name requests
    backend\\.venv\\Scripts\\python.exe scripts\\index_repository.py --git https://github.com/psf/requests --name requests
    backend\\.venv\\Scripts\\python.exe scripts\\index_repository.py --dir C:\\code\\myproject --name myproject
Prints the repository id and indexing statistics as JSON.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import _bootstrap  # noqa: F401  (adds backend/ to sys.path)

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.utils import new_id
from app.ingestion.file_filter import is_excluded_dir
from app.ingestion.git_clone import validate_branch, validate_git_url
from app.ingestion.pipeline import AcquireSpec, repo_source_dir, run_indexing
from app.models import repository_store as store
from app.models.database import init_db, transaction


def index(source_type: str, source_ref: str, name: str, spec: AcquireSpec, repo_id: str | None = None) -> dict:
    repo_id = repo_id or new_id("repo")
    with transaction() as conn:
        store.create_repository(conn, repo_id, name, source_type, source_ref)
    if spec.kind == "existing" and spec.archive_path is not None:
        # --dir: copy the directory (minus excluded folders) into FORGE's data directory first.
        destination = repo_source_dir(repo_id)
        shutil.copytree(
            spec.archive_path,
            destination,
            ignore=lambda _d, names: [n for n in names if is_excluded_dir(n)],
            symlinks=True,
        )
        spec = AcquireSpec(kind="existing")
    run_indexing(repo_id, spec)
    with transaction() as conn:
        return store.get_repository(conn, repo_id) or {}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--zip", type=Path, help="Path to a .zip archive")
    source.add_argument("--git", help="https Git URL on an allowed host")
    source.add_argument("--dir", type=Path, help="Local directory to copy and index")
    parser.add_argument("--name", required=True)
    parser.add_argument("--branch")
    args = parser.parse_args()

    configure_logging()
    settings = get_settings()
    settings.ensure_directories()
    init_db()

    if args.zip:
        # The pipeline deletes the archive after extraction, so hand it a copy.
        copy = settings.uploads_dir / f"cli_{args.zip.name}"
        shutil.copyfile(args.zip, copy)
        repo = index("zip", args.zip.name, args.name, AcquireSpec(kind="zip", archive_path=copy))
    elif args.git:
        url = validate_git_url(args.git, settings.git_allowed_host_list)
        repo = index("git", url, args.name, AcquireSpec(kind="git", url=url, branch=validate_branch(args.branch)))
    else:
        repo = index("local", str(args.dir), args.name, AcquireSpec(kind="existing", archive_path=args.dir.resolve()))

    print(json.dumps({k: repo.get(k) for k in ("id", "name", "status", "message", "error", "stats")}, indent=2))
    return 0 if repo.get("status") == "ready" else 1


if __name__ == "__main__":
    sys.exit(main())
