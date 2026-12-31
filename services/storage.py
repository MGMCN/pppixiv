from contextlib import contextmanager
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set


class StorageService:
    """Thread-safe SQLite metadata store for downloaded artworks and deduplication."""

    def __init__(self, db_path: str):
        self.db_path = os.path.abspath(db_path)
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS downloads (
                    illust_id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    author_id INTEGER,
                    author_name TEXT NOT NULL DEFAULT '',
                    illust_type TEXT NOT NULL DEFAULT 'illust',
                    page_count INTEGER NOT NULL DEFAULT 1,
                    files_json TEXT NOT NULL DEFAULT '[]',
                    primary_file TEXT NOT NULL DEFAULT '',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    total_bookmarks INTEGER NOT NULL DEFAULT 0,
                    width INTEGER NOT NULL DEFAULT 0,
                    height INTEGER NOT NULL DEFAULT 0,
                    x_restrict INTEGER NOT NULL DEFAULT 0,
                    ai_type INTEGER NOT NULL DEFAULT 0,
                    source_url TEXT NOT NULL DEFAULT '',
                    downloaded_at TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_downloads_author_id ON downloads(author_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_downloads_date ON downloads(downloaded_at DESC)")
            conn.commit()

    def _row_to_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["illust_id"],
            "title": row["title"],
            "author_id": row["author_id"],
            "author_name": row["author_name"],
            "type": row["illust_type"],
            "page_count": row["page_count"],
            "files": json.loads(row["files_json"] or "[]"),
            "primary_file": row["primary_file"],
            "tags": json.loads(row["tags_json"] or "[]"),
            "total_bookmarks": row["total_bookmarks"],
            "width": row["width"],
            "height": row["height"],
            "x_restrict": row["x_restrict"],
            "illust_ai_type": row["ai_type"],
            "url": row["source_url"] or f"https://www.pixiv.net/artworks/{row['illust_id']}",
            "downloaded_at": row["downloaded_at"],
        }

    def is_downloaded(self, illust_id: int) -> bool:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM downloads WHERE illust_id = ? LIMIT 1",
                (int(illust_id),),
            ).fetchone()
            return row is not None

    def get_downloaded_ids(self, ids: Optional[List[int]] = None) -> Set[int]:
        with self._lock, self._connect() as conn:
            if ids is None:
                rows = conn.execute("SELECT illust_id FROM downloads").fetchall()
                return {int(r["illust_id"]) for r in rows}
            cleaned = [int(i) for i in ids if str(i).isdigit()]
            if not cleaned:
                return set()
            placeholders = ",".join("?" for _ in cleaned)
            rows = conn.execute(
                f"SELECT illust_id FROM downloads WHERE illust_id IN ({placeholders})",
                cleaned,
            ).fetchall()
            return {int(r["illust_id"]) for r in rows}

    def record_download(
        self,
        illust_id: int,
        title: str,
        files: List[str],
        author_id: Optional[int] = None,
        author_name: str = "",
        illust_type: str = "illust",
        page_count: int = 1,
        tags: Optional[List[str]] = None,
        total_bookmarks: int = 0,
        width: int = 0,
        height: int = 0,
        x_restrict: int = 0,
        ai_type: int = 0,
        source_url: str = "",
    ) -> Dict[str, Any]:
        primary = files[0] if files else ""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO downloads (
                    illust_id, title, author_id, author_name, illust_type,
                    page_count, files_json, primary_file, tags_json,
                    total_bookmarks, width, height, x_restrict, ai_type,
                    source_url, downloaded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(illust_id) DO UPDATE SET
                    title = excluded.title,
                    author_id = COALESCE(excluded.author_id, downloads.author_id),
                    author_name = CASE WHEN excluded.author_name != '' THEN excluded.author_name ELSE downloads.author_name END,
                    illust_type = excluded.illust_type,
                    page_count = excluded.page_count,
                    files_json = excluded.files_json,
                    primary_file = excluded.primary_file,
                    tags_json = CASE WHEN excluded.tags_json != '[]' THEN excluded.tags_json ELSE downloads.tags_json END,
                    total_bookmarks = CASE WHEN excluded.total_bookmarks > 0 THEN excluded.total_bookmarks ELSE downloads.total_bookmarks END,
                    width = CASE WHEN excluded.width > 0 THEN excluded.width ELSE downloads.width END,
                    height = CASE WHEN excluded.height > 0 THEN excluded.height ELSE downloads.height END,
                    x_restrict = excluded.x_restrict,
                    ai_type = excluded.ai_type,
                    source_url = CASE WHEN excluded.source_url != '' THEN excluded.source_url ELSE downloads.source_url END,
                    downloaded_at = excluded.downloaded_at
                """,
                (
                    int(illust_id),
                    str(title or ""),
                    int(author_id) if author_id is not None and str(author_id).isdigit() else None,
                    str(author_name or ""),
                    str(illust_type or "illust"),
                    max(1, int(page_count or len(files) or 1)),
                    json.dumps(files, ensure_ascii=False),
                    primary,
                    json.dumps(tags or [], ensure_ascii=False),
                    int(total_bookmarks or 0),
                    int(width or 0),
                    int(height or 0),
                    int(x_restrict or 0),
                    int(ai_type or 0),
                    str(source_url or f"https://www.pixiv.net/artworks/{int(illust_id)}"),
                    now_iso,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM downloads WHERE illust_id = ?", (int(illust_id),)).fetchone()
            return self._row_to_dict(row)

    def get_record(self, illust_id: int) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM downloads WHERE illust_id = ?", (int(illust_id),)).fetchone()
            return self._row_to_dict(row) if row else None

    def delete_record(self, illust_id: int) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM downloads WHERE illust_id = ?", (int(illust_id),)).fetchone()
            if not row:
                return None
            record = self._row_to_dict(row)
            conn.execute("DELETE FROM downloads WHERE illust_id = ?", (int(illust_id),))
            conn.commit()
            return record

    def list_history(
        self,
        query: str = "",
        author_id: Optional[int] = None,
        limit: int = 60,
        offset: int = 0,
    ) -> Dict[str, Any]:
        clauses: List[str] = []
        params: List[Any] = []
        if query:
            like = f"%{query.strip()}%"
            clauses.append("(title LIKE ? OR author_name LIKE ? OR tags_json LIKE ? OR CAST(illust_id AS TEXT) LIKE ?)")
            params.extend([like, like, like, like])
        if author_id is not None:
            clauses.append("author_id = ?")
            params.append(int(author_id))

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        limit = max(1, min(200, int(limit)))
        offset = max(0, int(offset))

        with self._lock, self._connect() as conn:
            total = conn.execute(f"SELECT COUNT(*) AS cnt FROM downloads {where_sql}", params).fetchone()["cnt"]
            rows = conn.execute(
                f"SELECT * FROM downloads {where_sql} ORDER BY downloaded_at DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
            items = [self._row_to_dict(r) for r in rows]
        return {"items": items, "total": int(total), "limit": limit, "offset": offset}

    def get_stats(self) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS artworks, COALESCE(SUM(page_count), 0) AS pages, COUNT(DISTINCT author_id) AS artists FROM downloads"
            ).fetchone()
            return {
                "artworks": int(row["artworks"]),
                "pages": int(row["pages"]),
                "artists": int(row["artists"]),
            }
