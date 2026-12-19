"""Media scanner and shooting-date folder importer for Sony Alpha 7V."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from core.database import CatalogDatabase
from core.media_utils import (
    compute_fast_hash,
    extract_metadata,
    generate_thumbnail,
    is_supported_media,
)


@dataclass
class ScannedFile:
    source_path: Path
    meta: dict
    file_hash: str
    is_duplicate: bool


@dataclass
class ImportResult:
    imported_count: int
    skipped_duplicates: int
    error_count: int
    errors: list[str]


def detect_sony_media_roots(base_dir: Path) -> list[Path]:
    """Finds all media roots in base_dir (DCIM, M4ROOT/CLIP, AVCHD, XDROOT, MP_ROOT, etc.)."""
    # Always include base_dir so videos outside PRIVATE/M4ROOT/CLIP are never missed
    # when DCIM also exists.
    roots: list[Path] = [base_dir]
    return roots


def scan_source_folder(
    source_dir: Path,
    db: CatalogDatabase,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
) -> list[ScannedFile]:
    """Scans source_dir (auto-detecting Sony card structure) and returns ScannedFile list."""
    search_roots = detect_sony_media_roots(source_dir)
    candidate_paths: list[Path] = []
    skip_dirs = {"THMBNL", "AVF_INFO", "SONY", "MISC", "SUB", "$RECYCLE.BIN", "System Volume Information"}
    seen: set[Path] = set()
    for root in search_roots:
        for p in root.rglob("*"):
            if not p.is_file() or p.name.startswith("._"):
                continue
            if any(part.upper() in skip_dirs for part in p.relative_to(root).parts[:-1]):
                continue
            if is_supported_media(p) and p not in seen:
                seen.add(p)
                candidate_paths.append(p)

    candidate_paths.sort()
    results: list[ScannedFile] = []
    total = len(candidate_paths)

    for idx, path in enumerate(candidate_paths, start=1):
        if progress_cb:
            progress_cb(idx, total, path.name)
        meta = extract_metadata(path)
        fhash = compute_fast_hash(path)
        dup = db.is_duplicate(fhash, meta["file_size"], path.name)
        results.append(
            ScannedFile(
                source_path=path,
                meta=meta,
                file_hash=fhash,
                is_duplicate=dup,
            )
        )
    return results


def build_destination_path(
    dest_root: Path,
    shoot_date: str,
    file_name: str,
    folder_pattern: str = "YYYY/YYYY-MM-DD",
) -> Path:
    """Computes the target path inside a shooting-date folder, avoiding name collisions."""
    year = shoot_date[:4]
    month = shoot_date[:7]  # YYYY-MM

    if folder_pattern == "YYYY/YYYY-MM-DD":
        target_dir = dest_root / year / shoot_date
    elif folder_pattern == "YYYY/YYYY-MM/YYYY-MM-DD":
        target_dir = dest_root / year / month / shoot_date
    else:  # "YYYY-MM-DD"
        target_dir = dest_root / shoot_date

    target_dir.mkdir(parents=True, exist_ok=True)
    dest_path = target_dir / file_name

    # Handle filename collision safely
    if dest_path.exists():
        stem = dest_path.stem
        suffix = dest_path.suffix
        counter = 1
        while True:
            candidate = target_dir / f"{stem}_{counter}{suffix}"
            if not candidate.exists():
                dest_path = candidate
                break
            counter += 1

    return dest_path


def import_files(
    scanned_files: list[ScannedFile],
    dest_root: Path,
    db: CatalogDatabase,
    folder_pattern: str = "YYYY/YYYY-MM-DD",
    mode: str = "copy",  # "copy", "move", or "register_in_place"
    skip_duplicates: bool = True,
    copy_sidecar_xml: bool = True,
    thumb_dir: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
) -> ImportResult:
    """Imports scanned files into shooting-date folders and registers them in the catalog."""
    imported = 0
    skipped = 0
    errors: list[str] = []
    total = len(scanned_files)

    for idx, sf in enumerate(scanned_files, start=1):
        if progress_cb:
            progress_cb(idx, total, sf.source_path.name)

        if skip_duplicates and sf.is_duplicate:
            skipped += 1
            continue

        try:
            if mode == "register_in_place":
                final_path = sf.source_path
            else:
                final_path = build_destination_path(
                    dest_root=dest_root,
                    shoot_date=sf.meta["shoot_date"],
                    file_name=sf.source_path.name,
                    folder_pattern=folder_pattern,
                )
                if mode == "move":
                    shutil.move(str(sf.source_path), str(final_path))
                else:
                    shutil.copy2(str(sf.source_path), str(final_path))

                # Copy Sony XAVC XML sidecar if present
                if copy_sidecar_xml and sf.meta["media_type"] == "video":
                    xml_candidate = sf.source_path.with_name(f"{sf.source_path.stem}M01.XML")
                    if xml_candidate.exists():
                        dest_xml = final_path.with_name(f"{final_path.stem}M01.XML")
                        if not dest_xml.exists():
                            shutil.copy2(str(xml_candidate), str(dest_xml))

            thumb_path = generate_thumbnail(final_path, thumb_dir=thumb_dir)
            item_record = dict(sf.meta)
            item_record["file_path"] = str(final_path)
            item_record["file_name"] = final_path.name
            item_record["file_hash"] = sf.file_hash
            item_record["thumb_path"] = thumb_path
            db.add_media_item(item_record)
            imported += 1
        except Exception as exc:
            errors.append(f"{sf.source_path.name}: {exc}")

    return ImportResult(
        imported_count=imported,
        skipped_duplicates=skipped,
        error_count=len(errors),
        errors=errors,
    )
