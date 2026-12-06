"""Path safety, safe ZIP extraction, Git URL validation and file filtering."""

from __future__ import annotations

import stat
import zipfile
from pathlib import Path

import pytest

from app.core.errors import LimitExceededError, UnsafeInputError
from app.core.paths import normalize_relative_path, resolve_within
from app.ingestion.archive import safe_extract_zip
from app.ingestion.file_filter import is_excluded_file, scan_repository
from app.ingestion.git_clone import build_clone_command, validate_branch, validate_git_url

ALLOWED = ["github.com", "gitlab.com"]


# --- paths ------------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["../etc/passwd", "a/../../b", "/etc/passwd", "C:\\Windows\\x", "a\\..\\..\\b", "", "a\x00b", "."])
def test_normalize_rejects_unsafe_paths(bad: str) -> None:
    with pytest.raises(UnsafeInputError):
        normalize_relative_path(bad)


def test_normalize_accepts_and_cleans_relative_paths() -> None:
    assert normalize_relative_path("src\\app/./main.py") == "src/app/main.py"


def test_resolve_within_blocks_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    link = root / "link.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("Creating symlinks requires Developer Mode or admin rights on Windows")
    with pytest.raises(UnsafeInputError):
        resolve_within(root, "link.txt")


# --- zip extraction ---------------------------------------------------------------------------


def _zip(path: Path, entries: dict[str, bytes], symlink: str | None = None) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, "/etc/passwd")
    return path


LIMITS = {"max_total_bytes": 10 * 1024 * 1024, "max_entries": 1000, "max_compression_ratio": 200}


def test_zip_slip_entry_is_rejected(tmp_path: Path) -> None:
    archive = _zip(tmp_path / "evil.zip", {"ok.py": b"x = 1", "../../escape.py": b"boom"})
    with pytest.raises(UnsafeInputError):
        safe_extract_zip(archive, tmp_path / "out", **LIMITS)
    assert not (tmp_path / "escape.py").exists()
    assert not (tmp_path / "out" / "ok.py").exists(), "nothing is written when any entry is unsafe"


def test_absolute_entry_is_rejected(tmp_path: Path) -> None:
    archive = _zip(tmp_path / "abs.zip", {"/abs.py": b"x"})
    with pytest.raises(UnsafeInputError):
        safe_extract_zip(archive, tmp_path / "out", **LIMITS)


def test_symlinks_and_excluded_dirs_are_skipped_and_prefix_stripped(tmp_path: Path) -> None:
    archive = _zip(
        tmp_path / "repo.zip",
        {"proj-main/app.py": b"print(1)", "proj-main/node_modules/x.js": b"y", "proj-main/.git/HEAD": b"ref"},
        symlink="proj-main/link",
    )
    report = safe_extract_zip(archive, tmp_path / "out", **LIMITS)
    assert report.stripped_prefix == "proj-main"
    assert (tmp_path / "out" / "app.py").read_text() == "print(1)"
    assert not (tmp_path / "out" / "node_modules").exists()
    assert not (tmp_path / "out" / ".git").exists()
    assert not (tmp_path / "out" / "link").exists()
    assert report.entries_skipped == 3


def test_zip_bomb_ratio_is_rejected(tmp_path: Path) -> None:
    archive = _zip(tmp_path / "bomb.zip", {"zeros.txt": b"\0" * 5_000_000})
    with pytest.raises(UnsafeInputError, match="compression ratio"):
        safe_extract_zip(archive, tmp_path / "out", **LIMITS)


def test_total_size_limit_counts_written_bytes(tmp_path: Path) -> None:
    archive = _zip(tmp_path / "big.zip", {f"f{i}.txt": bytes(range(256)) * 400 for i in range(5)})
    with pytest.raises(LimitExceededError):
        safe_extract_zip(archive, tmp_path / "out", max_total_bytes=200_000, max_entries=1000, max_compression_ratio=1000)


def test_non_zip_is_rejected(tmp_path: Path) -> None:
    fake = tmp_path / "not.zip"
    fake.write_text("hello")
    with pytest.raises(UnsafeInputError):
        safe_extract_zip(fake, tmp_path / "out", **LIMITS)


# --- git ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/a/b",  # not https
        "file:///etc/passwd",
        "ssh://github.com/a/b",
        "https://user:token@github.com/a/b",  # credentials
        "https://169.254.169.254/latest/meta-data",  # SSRF target, not allowlisted
        "https://evil.com/a/b",
        "https://github.com:8443/a/b",
        "https://github.com/onlyowner",
        "https://github.com/a/../b",
    ],
)
def test_git_url_validation_rejects(url: str) -> None:
    with pytest.raises(UnsafeInputError):
        validate_git_url(url, ALLOWED)


def test_git_url_validation_normalises() -> None:
    assert validate_git_url("  https://GitHub.com/psf/requests/  ", ALLOWED) == "https://github.com/psf/requests"


@pytest.mark.parametrize("branch", ["--upload-pack=evil", "a..b", "a b", "x;rm"])
def test_branch_validation(branch: str) -> None:
    with pytest.raises(UnsafeInputError):
        validate_branch(branch)


def test_clone_command_is_hardened(tmp_path: Path) -> None:
    command = build_clone_command("https://github.com/a/b", tmp_path / "dst", "main")
    joined = " ".join(command)
    for flag in ("protocol.allow=never", "protocol.https.allow=always", "http.followRedirects=false",
                 "core.symlinks=false", "--depth 1", "--no-recurse-submodules"):
        assert flag in joined
    # The URL comes after `--`, so it can never be parsed as an option.
    assert command[command.index("--") + 1] == "https://github.com/a/b"


# --- file filtering -----------------------------------------------------------------------------


def test_scan_respects_exclusions_and_gitignore() -> None:
    sample = Path(__file__).parent / "fixtures" / "sample_repo"
    result = scan_repository(sample, max_file_bytes=512 * 1024, max_files=100)
    paths = {f.path for f in result.files}
    assert "shopapp/cart.py" in paths and "web/client.ts" in paths and "README.md" in paths
    assert "shopapp/secret_config.py" not in paths, "gitignored file must not be indexed"
    assert not any(p.startswith("node_modules") for p in paths)
    assert "debug.log" not in paths
    assert result.skipped["gitignored"] >= 1
    assert result.skipped["excluded_directory"] >= 1


def test_scan_skips_binary_minified_large_and_limits(tmp_path: Path) -> None:
    (tmp_path / "bin.py").write_bytes(b"\x00\x01binary")
    (tmp_path / "min.js").write_text("var a=1;" * 2000)
    (tmp_path / "big.py").write_text("x = 1\n" * 50_000)
    (tmp_path / "ok1.py").write_text("x = 1\n")
    (tmp_path / "ok2.py").write_text("y = 2\n")
    result = scan_repository(tmp_path, max_file_bytes=100_000, max_files=1)
    assert result.skipped["binary_or_non_utf8"] == 1
    assert result.skipped["minified_or_generated"] == 1
    assert result.skipped["too_large"] == 1
    assert len(result.files) == 1 and result.truncated


@pytest.mark.parametrize("name,excluded", [
    ("package-lock.json", True), ("app.min.js", True), ("CHANGELOG.md", True), ("HISTORY.rst", True),
    ("history.py", False), ("main.py", False), ("Cargo.lock", True),
])
def test_excluded_file_patterns(name: str, excluded: bool) -> None:
    assert is_excluded_file(name) is excluded
