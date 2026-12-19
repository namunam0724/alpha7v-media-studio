"""SQLite catalog database for Alpha 7V Media Manager."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Optional


DEFAULT_DB_DIR = Path.home() / ".alpha7v_manager"
DEFAULT_DB_PATH = DEFAULT_DB_DIR / "catalog.db"


class CatalogDatabase:
    """Manages media metadata, shooting dates, ratings, flags, and tags in SQLite."""

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS media_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT UNIQUE NOT NULL,
                    file_name TEXT NOT NULL,
                    file_ext TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    file_size INTEGER NOT NULL,
                    file_hash TEXT DEFAULT '',
                    shoot_date TEXT NOT NULL,
                    shoot_datetime TEXT NOT NULL,
                    camera_model TEXT DEFAULT '',
                    lens_model TEXT DEFAULT '',
                    iso TEXT DEFAULT '',
                    shutter_speed TEXT DEFAULT '',
                    aperture TEXT DEFAULT '',
                    focal_length TEXT DEFAULT '',
                    width INTEGER DEFAULT 0,
                    height INTEGER DEFAULT 0,
                    duration_sec REAL DEFAULT 0.0,
                    rating INTEGER DEFAULT 0,
                    flag INTEGER DEFAULT 0,
                    color_label TEXT DEFAULT '',
                    tags TEXT DEFAULT '',
                    memo TEXT DEFAULT '',
                    thumb_path TEXT DEFAULT '',
                    imported_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_shoot_date ON media_items(shoot_date)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_file_hash ON media_items(file_hash)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_media_type ON media_items(media_type)"
            )
            conn.commit()

    def add_media_item(self, item: dict[str, Any]) -> int:
        """Inserts or updates a media item and returns its row ID."""
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO media_items (
                    file_path, file_name, file_ext, media_type, file_size, file_hash,
                    shoot_date, shoot_datetime, camera_model, lens_model,
                    iso, shutter_speed, aperture, focal_length,
                    width, height, duration_sec, rating, flag, color_label,
                    tags, memo, thumb_path, imported_at
                ) VALUES (
                    :file_path, :file_name, :file_ext, :media_type, :file_size, :file_hash,
                    :shoot_date, :shoot_datetime, :camera_model, :lens_model,
                    :iso, :shutter_speed, :aperture, :focal_length,
                    :width, :height, :duration_sec, :rating, :flag, :color_label,
                    :tags, :memo, :thumb_path, :imported_at
                )
                ON CONFLICT(file_path) DO UPDATE SET
                    file_size=excluded.file_size,
                    file_hash=excluded.file_hash,
                    shoot_date=excluded.shoot_date,
                    shoot_datetime=excluded.shoot_datetime,
                    camera_model=excluded.camera_model,
                    lens_model=excluded.lens_model,
                    thumb_path=excluded.thumb_path
                """,
                {
                    "file_path": str(item["file_path"]),
                    "file_name": item["file_name"],
                    "file_ext": item["file_ext"].lower(),
                    "media_type": item["media_type"],
                    "file_size": int(item.get("file_size", 0)),
                    "file_hash": item.get("file_hash", ""),
                    "shoot_date": item["shoot_date"],
                    "shoot_datetime": item["shoot_datetime"],
                    "camera_model": item.get("camera_model", ""),
                    "lens_model": item.get("lens_model", ""),
                    "iso": item.get("iso", ""),
                    "shutter_speed": item.get("shutter_speed", ""),
                    "aperture": item.get("aperture", ""),
                    "focal_length": item.get("focal_length", ""),
                    "width": int(item.get("width", 0)),
                    "height": int(item.get("height", 0)),
                    "duration_sec": float(item.get("duration_sec", 0.0)),
                    "rating": int(item.get("rating", 0)),
                    "flag": int(item.get("flag", 0)),
                    "color_label": item.get("color_label", ""),
                    "tags": item.get("tags", ""),
                    "memo": item.get("memo", ""),
                    "thumb_path": item.get("thumb_path", ""),
                    "imported_at": item.get("imported_at", now_str),
                },
            )
            conn.commit()
            return int(cur.lastrowid or 0)

    def is_duplicate(self, file_hash: str, file_size: int, file_name: str) -> bool:
        """Checks if an identical file already exists in the catalog."""
        with self._connect() as conn:
            if file_hash:
                row = conn.execute(
                    "SELECT 1 FROM media_items WHERE file_hash = ? AND file_size = ? LIMIT 1",
                    (file_hash, file_size),
                ).fetchone()
                if row:
                    return True
            row = conn.execute(
                "SELECT 1 FROM media_items WHERE file_name = ? AND file_size = ? LIMIT 1",
                (file_name, file_size),
            ).fetchone()
            return row is not None

    def query_media(
        self,
        date_prefix: Optional[str] = None,
        folder_prefix: Optional[str] = None,
        media_type: Optional[str] = None,
        min_rating: int = 0,
        flag_filter: Optional[int] = None,
        color_filter: Optional[str] = None,
        search_text: Optional[str] = None,
        sort_by: str = "shoot_datetime DESC",
    ) -> list[dict[str, Any]]:
        """Queries media items with flexible filters."""
        allowed_sorts = {
            "shoot_datetime DESC",
            "shoot_datetime ASC",
            "file_name ASC",
            "file_name DESC",
            "rating DESC, shoot_datetime DESC",
        }
        order_clause = sort_by if sort_by in allowed_sorts else "shoot_datetime DESC"

        clauses: list[str] = []
        params: list[Any] = []

        if date_prefix:
            clauses.append("shoot_date LIKE ?")
            params.append(f"{date_prefix}%")
        if folder_prefix:
            norm = str(folder_prefix).rstrip("/\\")
            clauses.append("(file_path LIKE ? OR file_path LIKE ?)")
            params.extend([f"{norm}/%", f"{norm}\\%"])
        if media_type and media_type in ("photo", "video"):
            clauses.append("media_type = ?")
            params.append(media_type)
        if min_rating > 0:
            clauses.append("rating >= ?")
            params.append(min_rating)
        if flag_filter is not None:
            clauses.append("flag = ?")
            params.append(flag_filter)
        if color_filter:
            clauses.append("color_label = ?")
            params.append(color_filter)
        if search_text:
            like = f"%{search_text.strip()}%"
            clauses.append(
                "(file_name LIKE ? OR camera_model LIKE ? OR lens_model LIKE ? "
                "OR tags LIKE ? OR memo LIKE ? OR shoot_date LIKE ?)"
            )
            params.extend([like, like, like, like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM media_items {where_sql} ORDER BY {order_clause}"

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def get_date_tree(self) -> list[dict[str, Any]]:
        """Returns grouped counts by shoot_date (YYYY-MM-DD) ordered newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    shoot_date,
                    COUNT(*) AS total_count,
                    SUM(CASE WHEN media_type = 'photo' THEN 1 ELSE 0 END) AS photo_count,
                    SUM(CASE WHEN media_type = 'video' THEN 1 ELSE 0 END) AS video_count
                FROM media_items
                GROUP BY shoot_date
                ORDER BY shoot_date DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_folder_tree(self) -> list[dict[str, Any]]:
        """Returns unique parent folder paths with counts ordered alphabetically."""
        with self._connect() as conn:
            rows = conn.execute("SELECT file_path FROM media_items").fetchall()
        counts: dict[str, int] = {}
        for r in rows:
            parent = str(Path(r["file_path"]).parent)
            counts[parent] = counts.get(parent, 0) + 1
        return [
            {"folder_path": k, "total_count": counts[k]}
            for k in sorted(counts.keys())
        ]

    def relink_moved_item(
        self, file_hash: str, file_size: int, new_path: str, new_name: str, new_thumb: str
    ) -> bool:
        """If an identical file exists with a missing old path, update its path and keep metadata."""
        if not file_hash:
            return False
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, file_path FROM media_items WHERE file_hash = ? AND file_size = ?",
                (file_hash, file_size),
            ).fetchall()
            for r in rows:
                old_p = r["file_path"]
                if old_p == new_path:
                    return True
                if not os.path.exists(old_p):
                    conn.execute(
                        "UPDATE media_items SET file_path = ?, file_name = ?, thumb_path = ? WHERE id = ?",
                        (new_path, new_name, new_thumb, r["id"]),
                    )
                    conn.commit()
                    return True
        return False

    def get_stats(self) -> dict[str, int]:
        """Returns global catalog statistics."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN media_type = 'photo' THEN 1 ELSE 0 END) AS photos,
                    SUM(CASE WHEN media_type = 'video' THEN 1 ELSE 0 END) AS videos,
                    SUM(CASE WHEN flag = 1 THEN 1 ELSE 0 END) AS picks,
                    SUM(CASE WHEN flag = -1 THEN 1 ELSE 0 END) AS rejects,
                    SUM(CASE WHEN rating >= 3 THEN 1 ELSE 0 END) AS rated_3plus
                FROM media_items
                """
            ).fetchone()
            if not row:
                return {"total": 0, "photos": 0, "videos": 0, "picks": 0, "rejects": 0, "rated_3plus": 0}
            return {k: int(row[k] or 0) for k in row.keys()}

    def update_rating(self, item_id: int, rating: int) -> None:
        rating = max(0, min(5, int(rating)))
        with self._connect() as conn:
            conn.execute("UPDATE media_items SET rating = ? WHERE id = ?", (rating, item_id))
            conn.commit()

    def update_flag(self, item_id: int, flag: int) -> None:
        if flag not in (-1, 0, 1):
            flag = 0
        with self._connect() as conn:
            conn.execute("UPDATE media_items SET flag = ? WHERE id = ?", (flag, item_id))
            conn.commit()

    def update_color_label(self, item_id: int, color_label: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE media_items SET color_label = ? WHERE id = ?",
                (color_label, item_id),
            )
            conn.commit()

    def update_tags_memo(self, item_id: int, tags: str, memo: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE media_items SET tags = ?, memo = ? WHERE id = ?",
                (tags, memo, item_id),
            )
            conn.commit()

    def delete_item(self, item_id: int, delete_file: bool = False) -> None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT file_path, thumb_path FROM media_items WHERE id = ?", (item_id,)
            ).fetchone()
            if row:
                if delete_file and row["file_path"] and os.path.exists(row["file_path"]):
                    try:
                        os.remove(row["file_path"])
                    except OSError:
                        pass
                if row["thumb_path"] and os.path.exists(row["thumb_path"]):
                    try:
                        os.remove(row["thumb_path"])
                    except OSError:
                        pass
                conn.execute("DELETE FROM media_items WHERE id = ?", (item_id,))
                conn.commit()
