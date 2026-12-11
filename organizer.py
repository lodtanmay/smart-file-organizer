"""Smart Folder & File Organizer CLI.

Organizes files in a folder by category (and optionally by modification date),
archives old files, supports dry-run previews, undo history, and watch mode.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import shutil
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = Path(__file__).with_name("config.json")
HISTORY_FILENAME = ".organizer_history.json"
BUILTIN_DEFAULT_CONFIG: dict[str, Any] = {
    "categories": {
        "Images": [".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".ico", ".heic"],
        "Documents": [".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".epub"],
        "Spreadsheets": [".csv", ".xlsx", ".xls", ".ods", ".tsv"],
        "Presentations": [".ppt", ".pptx", ".odp", ".key"],
        "Audio": [".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"],
        "Video": [".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv"],
        "Archives": [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2"],
        "Code": [".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".css", ".json", ".yaml", ".yml", ".xml", ".sql", ".sh", ".ps1"],
        "Installers": [".exe", ".msi", ".msix", ".dmg", ".pkg", ".deb", ".appimage"],
    },
    "default_category": "Other",
    "ignore_extensions": [".tmp", ".part", ".crdownload", ".download", ".partial"],
    "ignore_names": ["desktop.ini", "thumbs.db", ".ds_store", ".organizer_history.json", "organizer.log"],
    "organize_by_date": False,
    "date_format": "%Y-%m",
    "skip_exact_duplicates": False,
    "archive_folder": "Archive",
}


@dataclass(frozen=True)
class MoveRecord:
    """Represents a single file move operation for reporting and undo."""

    source: str
    destination: str
    category: str
    action: str = "moved"
    size_bytes: int = 0


def load_config(config_path: Path | None = None) -> dict[str, Any]:
    """Load organizer settings from JSON, falling back to sensible defaults."""
    path = config_path or DEFAULT_CONFIG_PATH
    if config_path is None and not path.exists():
        data = BUILTIN_DEFAULT_CONFIG
    else:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)

    extension_map: dict[str, str] = {}
    for category, extensions in data.get("categories", {}).items():
        for ext in extensions:
            extension_map[ext.lower()] = category

    return {
        "extension_map": extension_map,
        "categories": list(data.get("categories", {}).keys()),
        "default_category": data.get("default_category", "Other"),
        "ignore_extensions": {ext.lower() for ext in data.get("ignore_extensions", [])},
        "ignore_names": {name.lower() for name in data.get("ignore_names", [])},
        "organize_by_date": bool(data.get("organize_by_date", False)),
        "date_format": data.get("date_format", "%Y-%m"),
        "skip_exact_duplicates": bool(data.get("skip_exact_duplicates", False)),
        "archive_folder": data.get("archive_folder", "Archive"),
    }


def file_sha256(path: Path, chunk_size: int = 65536) -> str:
    """Compute the SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def should_ignore(file_path: Path, config: dict[str, Any]) -> bool:
    """Return True if a file should be skipped (hidden, temp, or internal)."""
    name_lower = file_path.name.lower()
    if name_lower.startswith(".") or name_lower in config["ignore_names"]:
        return True
    return file_path.suffix.lower() in config["ignore_extensions"]


def resolve_category(file_path: Path, config: dict[str, Any]) -> str:
    """Determine the target category name for a file based on its extension."""
    return config["extension_map"].get(file_path.suffix.lower(), config["default_category"])


def resolve_destination_path(
    target_dir: Path,
    source_file: Path,
    skip_exact_duplicates: bool,
) -> Path | None:
    """Compute a non-colliding destination path, or None if an exact duplicate is skipped."""
    candidate = target_dir / source_file.name
    if not candidate.exists():
        return candidate

    if skip_exact_duplicates and file_sha256(candidate) == file_sha256(source_file):
        return None

    stem = source_file.stem
    suffix = source_file.suffix
    counter = 1
    while True:
        numbered = target_dir / f"{stem} ({counter}){suffix}"
        if not numbered.exists():
            return numbered
        if skip_exact_duplicates and file_sha256(numbered) == file_sha256(source_file):
            return None
        counter += 1


def build_target_directory(
    dest_root: Path,
    file_path: Path,
    config: dict[str, Any],
    by_date: bool,
    archive_cutoff: datetime | None,
) -> tuple[Path, str]:
    """Compute the destination directory and label for a file."""
    modified_dt = datetime.fromtimestamp(file_path.stat().st_mtime)
    if archive_cutoff is not None and modified_dt < archive_cutoff:
        archive_name = config["archive_folder"]
        date_folder = modified_dt.strftime(config["date_format"])
        return dest_root / archive_name / date_folder, archive_name

    category = resolve_category(file_path, config)
    target_dir = dest_root / category
    if by_date:
        target_dir = target_dir / modified_dt.strftime(config["date_format"])
    return target_dir, category


def save_history(source_dir: Path, records: list[MoveRecord]) -> None:
    """Append a batch of moves to the folder's undo history file."""
    moved_items = [
        {"source": r.source, "destination": r.destination, "category": r.category}
        for r in records
        if r.action == "moved"
    ]
    if not moved_items:
        return

    history_path = source_dir / HISTORY_FILENAME
    history: list[dict[str, Any]] = []
    if history_path.exists():
        try:
            with history_path.open("r", encoding="utf-8") as handle:
                loaded = json.load(handle)
                if isinstance(loaded, list):
                    history = loaded
        except (OSError, json.JSONDecodeError):
            history = []

    history.append(
        {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "moves": moved_items,
        }
    )
    # Keep the last 20 batches so history stays compact.
    history = history[-20:]
    with history_path.open("w", encoding="utf-8") as handle:
        json.dump(history, handle, indent=2)


def organize_folder(
    source_dir: Path,
    dest_dir: Path | None = None,
    config: dict[str, Any] | None = None,
    *,
    dry_run: bool = False,
    by_date: bool | None = None,
    archive_days: int | None = None,
    logger: logging.Logger | None = None,
) -> list[MoveRecord]:
    """Organize top-level files in source_dir into categorized folders inside dest_dir."""
    cfg = config or load_config()
    src = source_dir.expanduser().resolve()
    dst = (dest_dir or src).expanduser().resolve()
    log = logger or logging.getLogger("organizer")

    if not src.exists() or not src.is_dir():
        raise FileNotFoundError(f"Source directory does not exist: {src}")

    use_by_date = cfg["organize_by_date"] if by_date is None else by_date
    archive_cutoff = (
        datetime.now() - timedelta(days=archive_days) if archive_days is not None else None
    )

    records: list[MoveRecord] = []
    entries = sorted((p for p in src.iterdir() if p.is_file()), key=lambda p: p.name.lower())

    for entry in entries:
        if should_ignore(entry, cfg):
            log.debug("Ignoring %s", entry.name)
            continue

        size_bytes = entry.stat().st_size
        target_dir, category = build_target_directory(
            dst, entry, cfg, use_by_date, archive_cutoff
        )
        destination = resolve_destination_path(
            target_dir, entry, cfg["skip_exact_duplicates"]
        )

        if destination is None:
            log.info("Skipping exact duplicate: %s", entry.name)
            records.append(
                MoveRecord(str(entry), "", category, action="skipped_duplicate", size_bytes=size_bytes)
            )
            continue

        if dry_run:
            log.info("[DRY RUN] %s -> %s", entry.name, destination)
            records.append(
                MoveRecord(str(entry), str(destination), category, action="dry_run", size_bytes=size_bytes)
            )
            continue

        target_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(entry), str(destination))
        log.info("Moved %s -> %s", entry.name, destination)
        records.append(
            MoveRecord(str(entry), str(destination), category, action="moved", size_bytes=size_bytes)
        )

    if not dry_run:
        save_history(src, records)

    return records


def undo_last_run_records(
    source_dir: Path, logger: logging.Logger | None = None
) -> list[MoveRecord]:
    """Revert the most recent non-dry-run batch and return restored MoveRecords."""
    src = source_dir.expanduser().resolve()
    history_path = src / HISTORY_FILENAME
    log = logger or logging.getLogger("organizer")

    if not history_path.exists():
        log.info("No undo history found at %s", history_path)
        return []

    with history_path.open("r", encoding="utf-8") as handle:
        history = json.load(handle)

    if not history:
        log.info("Undo history is empty.")
        return []

    last_batch = history.pop()
    restored_records: list[MoveRecord] = []
    for item in reversed(last_batch.get("moves", [])):
        moved_to = Path(item["destination"])
        original = Path(item["source"])
        if not moved_to.exists():
            log.warning("Cannot restore missing file: %s", moved_to)
            continue

        size_bytes = moved_to.stat().st_size
        original.parent.mkdir(parents=True, exist_ok=True)
        target = resolve_destination_path(original.parent, original, skip_exact_duplicates=False)
        if target is None:
            continue
        shutil.move(str(moved_to), str(target))
        log.info("Restored %s -> %s", moved_to.name, target)
        restored_records.append(
            MoveRecord(
                source=str(moved_to),
                destination=str(target),
                category=item.get("category", "Restored"),
                action="restored",
                size_bytes=size_bytes,
            )
        )

        # Remove empty category folders left behind inside the destination tree.
        parent = moved_to.parent
        while parent != src and parent != parent.parent and parent.exists():
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent

    with history_path.open("w", encoding="utf-8") as handle:
        json.dump(history, handle, indent=2)

    return restored_records


def undo_last_run(source_dir: Path, logger: logging.Logger | None = None) -> int:
    """Revert the most recent non-dry-run batch using .organizer_history.json."""
    return len(undo_last_run_records(source_dir, logger=logger))


def configure_logging(log_file: Path | None, verbose: bool) -> logging.Logger:
    """Configure console and optional file logging."""
    logger = logging.getLogger("organizer")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.handlers.clear()

    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Smart Folder & File Organizer — sort files by type, date, or age."
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=Path.home() / "Downloads",
        help="Folder to organize (default: ~/Downloads).",
    )
    parser.add_argument(
        "--dest",
        type=Path,
        default=None,
        help="Destination root folder (default: same as --source).",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help="Path to JSON configuration file.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview planned moves without changing any files.",
    )
    parser.add_argument(
        "--by-date",
        action="store_true",
        help="Group files into YYYY-MM subfolders inside each category.",
    )
    parser.add_argument(
        "--archive-days",
        type=int,
        default=None,
        help="Move files older than N days into Archive/YYYY-MM.",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Continuously poll the source folder for new files.",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=10,
        help="Polling interval in seconds when --watch is enabled (default: 10).",
    )
    parser.add_argument(
        "--undo",
        action="store_true",
        help="Revert the most recent organize run in --source.",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=None,
        help="Optional path to write log output.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    logger = configure_logging(args.log_file, args.verbose)

    if args.undo:
        restored = undo_last_run(args.source, logger=logger)
        logger.info("Undo complete. Restored %d file(s).", restored)
        return 0

    config = load_config(args.config)
    by_date_flag: bool | None = True if args.by_date else None

    def run_once() -> None:
        records = organize_folder(
            args.source,
            args.dest,
            config,
            dry_run=args.dry_run,
            by_date=by_date_flag,
            archive_days=args.archive_days,
            logger=logger,
        )
        moved_count = sum(1 for r in records if r.action in {"moved", "dry_run"})
        skipped_count = sum(1 for r in records if r.action == "skipped_duplicate")
        logger.info(
            "Summary: %d file(s) %s, %d duplicate(s) skipped.",
            moved_count,
            "would be moved" if args.dry_run else "moved",
            skipped_count,
        )

    if not args.watch:
        run_once()
        return 0

    logger.info("Watching %s every %d second(s). Press Ctrl+C to stop.", args.source, args.interval)
    try:
        while True:
            run_once()
            time.sleep(max(1, args.interval))
    except KeyboardInterrupt:
        logger.info("Watch mode stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
