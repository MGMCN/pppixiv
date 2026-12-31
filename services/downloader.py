import io
import logging
import os
import queue
import re
import threading
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

_SAFE_SEGMENT_RE = re.compile(r"[^\w\-.() ]+", re.UNICODE)
_TEMPLATE_KEY_RE = re.compile(r"\{(author_name|author_id|title|id|page)\}")
_ALLOWED_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}


def sanitize_filename_segment(value: object, fallback: str = "untitled", max_len: int = 80) -> str:
    text = str(value or "").strip()
    text = text.replace("/", "_").replace("\\", "_").replace("..", "_")
    text = _SAFE_SEGMENT_RE.sub("_", text)
    text = re.sub(r"\s+", " ", text).strip(" ._")
    if not text:
        return fallback
    return text[:max_len].rstrip(" ._") or fallback


def guess_extension(url: str, fallback: str = ".jpg") -> str:
    path = urlparse(url or "").path
    _, ext = os.path.splitext(path)
    ext = ext.lower()
    return ext if ext in _ALLOWED_EXTS else fallback


def resolve_safe_path(download_dir: str, rel_path: str) -> str:
    base = os.path.abspath(download_dir)
    # Normalize separators and strip leading slashes so rel_path cannot escape base.
    cleaned = rel_path.replace("\\", "/").lstrip("/")
    target = os.path.abspath(os.path.join(base, cleaned))
    if os.path.commonpath([base, target]) != base:
        raise ValueError(f"Unsafe target path outside download directory: {rel_path}")
    return target


def build_relative_path(
    template: str,
    illust_id: int,
    title: str,
    author_id: Optional[int],
    author_name: str,
    page: int,
    ext: str,
    multi_page: bool = False,
) -> str:
    safe_template = (template or "{author_name}/{title}_{id}").strip().replace("\\", "/")
    safe_template = safe_template.lstrip("/")

    ctx = {
        "author_name": sanitize_filename_segment(author_name, fallback=str(author_id or "unknown")),
        "author_id": sanitize_filename_segment(author_id, fallback="0"),
        "title": sanitize_filename_segment(title, fallback=str(illust_id)),
        "id": str(int(illust_id)),
        "page": f"p{page}",
    }

    has_page_token = "{page}" in safe_template
    rendered = _TEMPLATE_KEY_RE.sub(lambda m: ctx[m.group(1)], safe_template)
    # Remove any unknown braces or traversal segments.
    parts = [p for p in rendered.split("/") if p and p not in (".", "..")]
    if not parts:
        parts = [f"{ctx['title']}_{ctx['id']}"]
    parts = [sanitize_filename_segment(p, fallback="item", max_len=120) for p in parts]
    if multi_page and not has_page_token:
        parts[-1] = f"{parts[-1]}_p{page}"

    ext = ext.lower() if ext.startswith(".") else f".{ext.lower()}"
    if ext not in _ALLOWED_EXTS:
        ext = ".jpg"
    return "/".join(parts) + ext


def convert_ugoira_zip_to_animation(zip_bytes: bytes, frames: List[Dict[str, Any]], output_format: str = "gif") -> Tuple[bytes, str]:
    """Assemble a Pixiv Ugoira ZIP archive into an animated GIF or WebP."""
    from PIL import Image

    if not frames:
        raise ValueError("Ugoira metadata contains no frames.")
    fmt = "webp" if (output_format or "").lower() == "webp" else "gif"

    pil_frames = []
    durations = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for frame in frames:
            name = frame.get("file")
            if not name or name not in zf.namelist():
                continue
            delay = max(10, int(frame.get("delay") or 100))
            with zf.open(name) as fh:
                img = Image.open(io.BytesIO(fh.read()))
                img = img.convert("RGBA" if fmt == "webp" else "RGB")
                pil_frames.append(img)
                durations.append(delay)

    if not pil_frames:
        raise ValueError("No readable frame images found in Ugoira archive.")

    out_buf = io.BytesIO()
    if fmt == "webp":
        pil_frames[0].save(
            out_buf,
            format="WEBP",
            save_all=True,
            append_images=pil_frames[1:],
            duration=durations,
            loop=0,
            quality=85,
        )
        return out_buf.getvalue(), ".webp"

    paletted = [f.quantize(colors=256, method=Image.Quantize.MEDIANCUT) for f in pil_frames]
    paletted[0].save(
        out_buf,
        format="GIF",
        save_all=True,
        append_images=paletted[1:],
        duration=durations,
        loop=0,
        optimize=False,
        disposal=2,
    )
    return out_buf.getvalue(), ".gif"


class DownloadManager:
    """Concurrent batch download manager with SQLite deduplication and SSE progress."""

    def __init__(
        self,
        download_dir: str,
        storage,
        fetch_bytes_fn: Callable[[str], Tuple[bytes, str]],
        get_detail_fn: Optional[Callable[[int], Optional[Dict[str, Any]]]] = None,
        get_ugoira_fn: Optional[Callable[[int], Optional[Dict[str, Any]]]] = None,
        filename_template: str = "{author_name}/{title}_{id}",
        max_workers: int = 4,
        ugoira_format: str = "gif",
    ):
        self.download_dir = os.path.abspath(download_dir)
        os.makedirs(self.download_dir, exist_ok=True)
        self.storage = storage
        self.fetch_bytes_fn = fetch_bytes_fn
        self.get_detail_fn = get_detail_fn
        self.get_ugoira_fn = get_ugoira_fn
        self.filename_template = filename_template
        self.max_workers = max(1, min(8, int(max_workers)))
        self.ugoira_format = "webp" if (ugoira_format or "").lower() == "webp" else "gif"

        self._lock = threading.RLock()
        self._tasks: Dict[str, Dict[str, Any]] = {}
        self._subscribers: Dict[str, List[queue.Queue]] = {}
        self._cancel_flags: Dict[str, threading.Event] = {}
        self._executor = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="pppixiv-dl")

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _publish(self, task_id: str, event_name: str, payload: Dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers.get(task_id, []))
        message = {"event": event_name, "data": payload}
        for q in subs:
            try:
                q.put_nowait(message)
            except queue.Full:
                pass

    def _snapshot(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return None
            return {
                "id": task["id"],
                "status": task["status"],
                "total": task["total"],
                "completed": task["completed"],
                "succeeded": task["succeeded"],
                "skipped": task["skipped"],
                "failed": task["failed"],
                "created_at": task["created_at"],
                "finished_at": task["finished_at"],
                "items": [dict(it) for it in task["items"]],
            }

    def list_tasks(self) -> List[Dict[str, Any]]:
        with self._lock:
            ids = list(self._tasks.keys())
        snapshots = [self._snapshot(tid) for tid in reversed(ids[-20:])]
        return [s for s in snapshots if s is not None]

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        return self._snapshot(task_id)

    def cancel_task(self, task_id: str) -> bool:
        with self._lock:
            ev = self._cancel_flags.get(task_id)
            task = self._tasks.get(task_id)
            if not ev or not task:
                return False
            ev.set()
            if task["status"] in ("queued", "running"):
                task["status"] = "cancelled"
                task["finished_at"] = self._now()
        snap = self._snapshot(task_id)
        if snap:
            self._publish(task_id, "cancelled", snap)
        return True

    def subscribe(self, task_id: str) -> Iterator[Tuple[str, Dict[str, Any]]]:
        q: queue.Queue = queue.Queue(maxsize=256)
        with self._lock:
            if task_id not in self._tasks:
                return
            self._subscribers.setdefault(task_id, []).append(q)
        try:
            snap = self._snapshot(task_id)
            if snap:
                yield ("snapshot", snap)
                if snap["status"] in ("done", "cancelled", "failed"):
                    return
            while True:
                try:
                    msg = q.get(timeout=15.0)
                    yield (msg["event"], msg["data"])
                    if msg["event"] in ("done", "cancelled"):
                        break
                except queue.Empty:
                    snap = self._snapshot(task_id)
                    if not snap:
                        break
                    yield ("ping", {"status": snap["status"], "completed": snap["completed"], "total": snap["total"]})
                    if snap["status"] in ("done", "cancelled", "failed"):
                        break
        finally:
            with self._lock:
                subs = self._subscribers.get(task_id, [])
                if q in subs:
                    subs.remove(q)

    def download_single(self, item: Dict[str, Any], force: bool = False) -> Dict[str, Any]:
        """Download a single artwork (single page, multi-page manga, or Ugoira)."""
        illust_id = int(item["id"])
        title = item.get("title") or str(illust_id)
        user = item.get("user") or {}
        author_id = item.get("author_id") if item.get("author_id") is not None else user.get("id")
        author_name = item.get("author_name") or user.get("name") or ""
        illust_type = item.get("type") or "illust"
        original_urls = list(item.get("original_urls") or [])
        if not original_urls and item.get("download_url"):
            original_urls = [item["download_url"]]
        tags_raw = item.get("tags") or []
        tags = [t["name"] if isinstance(t, dict) else str(t) for t in tags_raw if t]

        if not force and self.storage and self.storage.is_downloaded(illust_id):
            rec = self.storage.get_record(illust_id)
            files = rec["files"] if rec else []
            if files and all(os.path.exists(resolve_safe_path(self.download_dir, f)) for f in files):
                return {"id": illust_id, "title": title, "status": "skipped", "files": files, "message": "Already downloaded"}

        # Hydrate missing URLs or metadata when caller only provided an illust_id.
        if (not original_urls or (illust_type == "illust" and item.get("page_count", 1) > len(original_urls))) and self.get_detail_fn:
            detail = self.get_detail_fn(illust_id)
            if detail:
                title = detail.get("title") or title
                d_user = detail.get("user") or {}
                author_id = author_id if author_id is not None else d_user.get("id")
                author_name = author_name or d_user.get("name") or ""
                illust_type = detail.get("type") or illust_type
                original_urls = list(detail.get("original_urls") or original_urls)
                if not tags:
                    tags = [t["name"] if isinstance(t, dict) else str(t) for t in detail.get("tags") or [] if t]
                item = {**detail, **item, "title": title, "type": illust_type}

        saved_files: List[str] = []
        if illust_type == "ugoira" and self.get_ugoira_fn:
            ugoira_meta = self.get_ugoira_fn(illust_id)
            if not ugoira_meta:
                raise RuntimeError("Ugoira metadata unavailable.")
            zip_urls = ugoira_meta.get("zip_urls") or {}
            zip_url = zip_urls.get("medium") or next(iter(zip_urls.values()), None)
            if not zip_url:
                raise RuntimeError("Ugoira ZIP URL missing.")
            zip_bytes, _ = self.fetch_bytes_fn(zip_url)
            anim_bytes, ext = convert_ugoira_zip_to_animation(
                zip_bytes,
                ugoira_meta.get("frames") or [],
                output_format=self.ugoira_format,
            )
            rel_path = build_relative_path(
                self.filename_template, illust_id, title, author_id, author_name, page=0, ext=ext, multi_page=False
            )
            abs_path = resolve_safe_path(self.download_dir, rel_path)
            os.makedirs(os.path.dirname(abs_path), exist_ok=True)
            with open(abs_path, "wb") as fh:
                fh.write(anim_bytes)
            saved_files.append(rel_path)
        else:
            if not original_urls:
                raise RuntimeError(f"No downloadable URL found for illust {illust_id}.")
            multi_page = len(original_urls) > 1
            for page_idx, url in enumerate(original_urls):
                data, _ = self.fetch_bytes_fn(url)
                ext = guess_extension(url)
                rel_path = build_relative_path(
                    self.filename_template,
                    illust_id,
                    title,
                    author_id,
                    author_name,
                    page=page_idx,
                    ext=ext,
                    multi_page=multi_page,
                )
                abs_path = resolve_safe_path(self.download_dir, rel_path)
                os.makedirs(os.path.dirname(abs_path), exist_ok=True)
                with open(abs_path, "wb") as fh:
                    fh.write(data)
                saved_files.append(rel_path)

        if self.storage:
            self.storage.record_download(
                illust_id=illust_id,
                title=title,
                files=saved_files,
                author_id=author_id,
                author_name=author_name,
                illust_type=illust_type,
                page_count=len(saved_files),
                tags=tags,
                total_bookmarks=int(item.get("total_bookmarks") or 0),
                width=int(item.get("width") or 0),
                height=int(item.get("height") or 0),
                x_restrict=int(item.get("x_restrict") or 0),
                ai_type=int(item.get("illust_ai_type") or 0),
                source_url=item.get("url") or f"https://www.pixiv.net/artworks/{illust_id}",
            )

        return {
            "id": illust_id,
            "title": title,
            "status": "succeeded",
            "files": saved_files,
            "message": saved_files[0] if saved_files else "Downloaded",
        }

    def enqueue_batch(self, items: List[Dict[str, Any]], force: bool = False) -> Dict[str, Any]:
        if not items:
            raise ValueError("Batch item list is empty.")

        task_id = uuid.uuid4().hex[:12]
        task_items = []
        for raw in items:
            iid = int(raw["id"])
            task_items.append({
                "id": iid,
                "title": raw.get("title") or str(iid),
                "status": "queued",
                "files": [],
                "message": "",
            })

        cancel_ev = threading.Event()
        with self._lock:
            self._tasks[task_id] = {
                "id": task_id,
                "status": "running",
                "total": len(items),
                "completed": 0,
                "succeeded": 0,
                "skipped": 0,
                "failed": 0,
                "created_at": self._now(),
                "finished_at": None,
                "items": task_items,
            }
            self._cancel_flags[task_id] = cancel_ev

        runner = threading.Thread(
            target=self._run_batch,
            args=(task_id, items, force, cancel_ev),
            daemon=True,
            name=f"pppixiv-batch-{task_id}",
        )
        runner.start()
        return self._snapshot(task_id)

    def _run_batch(self, task_id: str, items: List[Dict[str, Any]], force: bool, cancel_ev: threading.Event) -> None:
        def _worker(index: int, raw: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
            if cancel_ev.is_set():
                return index, {"id": int(raw["id"]), "title": raw.get("title") or str(raw["id"]), "status": "cancelled", "files": [], "message": "Cancelled"}
            try:
                return index, self.download_single(raw, force=force)
            except Exception as exc:
                logger.warning("Download failed for illust %s: %s", raw.get("id"), exc)
                return index, {"id": int(raw["id"]), "title": raw.get("title") or str(raw["id"]), "status": "failed", "files": [], "message": str(exc)}

        futures = [self._executor.submit(_worker, idx, raw) for idx, raw in enumerate(items)]
        for fut in as_completed(futures):
            index, result = fut.result()
            with self._lock:
                task = self._tasks[task_id]
                task["items"][index].update(result)
                task["completed"] += 1
                st = result["status"]
                if st == "succeeded":
                    task["succeeded"] += 1
                elif st == "skipped":
                    task["skipped"] += 1
                elif st == "failed":
                    task["failed"] += 1
                snap = self._snapshot(task_id)
            self._publish(task_id, "progress", {"item": result, "task": snap})

        with self._lock:
            task = self._tasks[task_id]
            if task["status"] != "cancelled":
                task["status"] = "cancelled" if cancel_ev.is_set() else "done"
                task["finished_at"] = self._now()
            final_snap = self._snapshot(task_id)
        final_event = "cancelled" if final_snap and final_snap["status"] == "cancelled" else "done"
        if final_snap:
            self._publish(task_id, final_event, final_snap)
