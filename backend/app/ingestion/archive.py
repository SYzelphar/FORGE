"""Safe ZIP extraction.

An uploaded archive is untrusted. Defences, all enforced before or while writing to disk:
* Zip Slip: every entry name is normalised; absolute paths, drive letters and `..` are rejected, and
  the final resolved path must stay inside the destination.
* Symlinks inside the archive are skipped (they could point anywhere on the host).
* Zip bombs: limits on entry count, total uncompressed size and per-entry compression ratio. Sizes are
  enforced on the bytes actually written, not on the (forgeable) sizes in the archive headers.
* Excluded directories (node_modules, .git, ...) are not extracted at all.
If every entry sits under one top-level folder (as GitHub archives do) that folder is stripped.
"""

from __future__ import annotations

import shutil
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from app.core.errors import LimitExceededError, UnsafeInputError
from app.core.paths import normalize_relative_path, resolve_within
from app.ingestion.file_filter import is_excluded_dir

_COPY_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class ExtractionReport:
    files_extracted: int
    bytes_extracted: int
    entries_skipped: int
    stripped_prefix: str | None


def _common_top_level(names: list[str]) -> str | None:
    tops = {PurePosixPath(n).parts[0] for n in names if PurePosixPath(n).parts}
    if len(tops) != 1:
        return None
    top = next(iter(tops))
    # Only strip when the single top-level entry is a directory, not a lone file.
    return top if all(len(PurePosixPath(n).parts) > 1 or n.endswith("/") for n in names) else None


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    mode = info.external_attr >> 16
    return stat.S_ISLNK(mode)


def safe_extract_zip(
    archive_path: Path,
    destination: Path,
    *,
    max_total_bytes: int,
    max_entries: int,
    max_compression_ratio: int,
) -> ExtractionReport:
    if not zipfile.is_zipfile(archive_path):
        raise UnsafeInputError("The uploaded file is not a valid ZIP archive.")

    destination.mkdir(parents=True, exist_ok=True)
    written_total = 0
    files_extracted = 0
    skipped = 0

    with zipfile.ZipFile(archive_path) as archive:
        infos = archive.infolist()
        if len(infos) > max_entries:
            raise LimitExceededError(f"Archive has {len(infos)} entries (limit {max_entries}).")

        # Validate every name up front so a malicious entry aborts before anything is written.
        normalized: list[tuple[zipfile.ZipInfo, str]] = []
        for info in infos:
            name = info.filename.replace("\\", "/")
            if name.endswith("/"):
                continue  # directory entry; directories are created on demand
            try:
                rel = normalize_relative_path(name)
            except UnsafeInputError as exc:
                raise UnsafeInputError(f"Unsafe path in archive: {info.filename!r}") from exc
            normalized.append((info, rel))

        prefix = _common_top_level([rel for _, rel in normalized])

        for info, rel in normalized:
            if prefix:
                rel = rel[len(prefix) + 1 :]
            parts = PurePosixPath(rel).parts
            if not parts or any(is_excluded_dir(part) for part in parts[:-1]) or _is_symlink(info):
                skipped += 1
                continue
            if info.flag_bits & 0x1:
                raise UnsafeInputError("Encrypted ZIP entries are not supported.")
            if info.compress_size > 0 and info.file_size / info.compress_size > max_compression_ratio:
                raise UnsafeInputError(
                    f"Suspicious compression ratio for {info.filename!r} (possible zip bomb)."
                )

            target = resolve_within(destination, rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, open(target, "wb") as sink:
                while True:
                    block = source.read(_COPY_CHUNK)
                    if not block:
                        break
                    written_total += len(block)
                    if written_total > max_total_bytes:
                        raise LimitExceededError(
                            f"Extracted size exceeds the {max_total_bytes // (1024 * 1024)} MB repository limit."
                        )
                    sink.write(block)
            files_extracted += 1

    return ExtractionReport(files_extracted, written_total, skipped, prefix)


def remove_tree(path: Path) -> None:
    """Delete a directory tree, tolerating read-only files (common in git checkouts on Windows)."""

    def _on_error(func, failing_path, _exc):  # type: ignore[no-untyped-def]
        Path(failing_path).chmod(stat.S_IWRITE)
        func(failing_path)

    if path.exists():
        shutil.rmtree(path, onexc=_on_error)
