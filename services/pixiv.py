import logging
import os
import threading
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import pixivpy3 as pixiv
import requests

from app.config import save_persisted_token
from .base import BaseService
from .downloader import DownloadManager, resolve_safe_path
from .parser.parser_factory import ParserFactory
from .storage import StorageService

ALLOWED_IMAGE_HOSTS = {"i.pximg.net", "s.pximg.net", "i-cf.pximg.net"}
MAX_PROXY_BYTES = 25 * 1024 * 1024
PIXIV_REFERER = "https://www.pixiv.net/"
PIXIV_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"


def validate_pximg_url(url: str) -> str:
    """Validate that an image/archive URL targets an official Pixiv CDN host."""
    raw = (url or "").strip()
    if not raw:
        raise ValueError("Image URL is empty.")
    parsed = urlparse(raw)
    if parsed.scheme != "https":
        raise ValueError("Only HTTPS URLs are permitted.")
    if parsed.username or parsed.password:
        raise ValueError("URLs with embedded credentials are not permitted.")
    hostname = (parsed.hostname or "").lower()
    if hostname not in ALLOWED_IMAGE_HOSTS:
        raise ValueError(f"Disallowed host for image proxy: {hostname or 'unknown'}")
    if parsed.port not in (None, 443):
        raise ValueError("Only default HTTPS port 443 is permitted.")
    return raw


class Pixiv(BaseService):
    """Pixiv API service using OAuth refresh_token authentication (no browser required)."""

    def __init__(
        self,
        service_name: str = "pixiv",
        refresh_token: str = "",
        proxies: Optional[Dict[str, str]] = None,
        download_dir: str = "./Illusts",
        data_dir: str = "./data",
        filename_template: str = "{author_name}/{title}_{id}",
        max_workers: int = 4,
        ugoira_format: str = "gif",
        retry: int = 3,
        interval: int = 3500,
    ):
        super().__init__(service_name=service_name)
        self.logger = logging.getLogger(__name__)
        self.refresh_token_value = (refresh_token or "").strip()
        self.proxies = dict(proxies or {})
        self.download_dir = os.path.abspath(download_dir)
        self.data_dir = os.path.abspath(data_dir)
        os.makedirs(self.download_dir, exist_ok=True)
        os.makedirs(self.data_dir, exist_ok=True)

        self.retry = max(1, int(retry))
        self.interval = max(300, int(interval))
        self.authenticated = False
        self.user_info: Dict[str, Any] = {}
        self.last_error: str = ""

        self._stop_event = threading.Event()
        self._refresh_thread: Optional[threading.Thread] = None
        self._auth_lock = threading.Lock()
        self._http = requests.Session()
        self._http.headers.update({"Referer": PIXIV_REFERER, "User-Agent": PIXIV_UA})

        self.pixivApi = pixiv.AppPixivAPI(proxies=self.proxies or None)
        self.tagParser = ParserFactory.create_parser("tags")
        self.illustParser = ParserFactory.create_parser("illusts")

        self.storage = StorageService(os.path.join(self.data_dir, "pppixiv.db"))
        self.downloader = DownloadManager(
            download_dir=self.download_dir,
            storage=self.storage,
            fetch_bytes_fn=self.fetch_pximg,
            get_detail_fn=self._get_detail_dict,
            get_ugoira_fn=self.get_ugoira_metadata,
            filename_template=filename_template,
            max_workers=max_workers,
            ugoira_format=ugoira_format,
        )

    def set_logger(self, logger) -> None:
        super().set_logger(logger)
        self.tagParser.set_logger(logger)
        self.illustParser.set_logger(logger)

    def get_status(self) -> Dict[str, Any]:
        return {
            "authenticated": self.authenticated,
            "needs_auth": not self.authenticated,
            "user": self.user_info,
            "last_error": self.last_error,
            "proxy_enabled": bool(self.proxies),
            "ugoira_format": self.downloader.ugoira_format,
            "filename_template": self.downloader.filename_template,
            "max_workers": self.downloader.max_workers,
            "stats": self.storage.get_stats(),
        }

    def authentication(self) -> bool:
        if not self.refresh_token_value:
            self.authenticated = False
            self.last_error = "PIXIV_REFRESH_TOKEN is not configured."
            return False

        with self._auth_lock:
            for attempt in range(self.retry):
                try:
                    res = self.pixivApi.auth(refresh_token=self.refresh_token_value)
                    user = (res or {}).get("user") or {}
                    self.user_info = {
                        "id": user.get("id") or getattr(self.pixivApi, "user_id", None),
                        "name": user.get("name") or "",
                        "account": user.get("account") or "",
                    }
                    self.authenticated = True
                    self.last_error = ""
                    self.logger.info("Pixiv authentication succeeded for user id=%s", self.user_info.get("id"))
                    return True
                except Exception as exc:
                    self.last_error = str(exc)
                    self.logger.warning("Pixiv auth attempt %d/%d failed: %s", attempt + 1, self.retry, exc)
                    if attempt + 1 < self.retry:
                        self._stop_event.wait(min(2 ** attempt, 8))

            self.authenticated = False
            return False

    def set_refresh_token(self, token: str, persist: bool = True) -> Tuple[bool, str]:
        cleaned = (token or "").strip()
        if not cleaned:
            return False, "Refresh token cannot be empty."
        self.refresh_token_value = cleaned
        ok = self.authentication()
        if not ok:
            return False, self.last_error or "Authentication failed with the supplied token."
        if persist:
            save_persisted_token(self.data_dir, cleaned)
        self._ensure_refresh_thread()
        return True, "Authenticated successfully."

    def start_pixiv_session(self) -> Tuple[bool, str]:
        if not self.refresh_token_value:
            msg = "No PIXIV_REFRESH_TOKEN configured; starting in onboarding mode."
            self.logger.info(msg)
            return False, msg

        success = self.authentication()
        if success:
            self._ensure_refresh_thread()
            return True, "Pixiv session started."
        return False, self.last_error or "Pixiv authentication failed."

    def _ensure_refresh_thread(self) -> None:
        if self._refresh_thread and self._refresh_thread.is_alive():
            return
        self._stop_event.clear()
        self._refresh_thread = threading.Thread(
            target=self._refresh_loop,
            daemon=True,
            name="pppixiv-token-refresh",
        )
        self._refresh_thread.start()

    def _refresh_loop(self) -> None:
        backoff = self.interval
        while not self._stop_event.wait(backoff):
            if not self.refresh_token_value:
                backoff = self.interval
                continue
            if self.authentication():
                backoff = self.interval
            else:
                backoff = min(300, max(30, backoff // 2 if backoff == self.interval else backoff * 2))

    def shutdown(self) -> None:
        self._stop_event.set()

    def _require_auth(self) -> Optional[str]:
        if not self.authenticated:
            return "Not authenticated. Configure PIXIV_REFRESH_TOKEN via the setup modal or auth_helper.py."
        return None

    def _parse_with_history(self, illusts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        ids = [int(i["id"]) for i in illusts if "id" in i]
        downloaded_ids = self.storage.get_downloaded_ids(ids)
        return self.illustParser.parse(illusts, downloaded_ids=downloaded_ids)

    def _extract_next_offset(self, res: Any) -> Optional[int]:
        next_url = res.get("next_url") if hasattr(res, "get") else getattr(res, "next_url", None)
        if not next_url:
            return None
        qs = self.pixivApi.parse_qs(next_url) or {}
        raw = qs.get("offset")
        return int(raw) if raw is not None and str(raw).isdigit() else None

    def _extract_next_bookmark_id(self, res: Any) -> Optional[str]:
        next_url = res.get("next_url") if hasattr(res, "get") else getattr(res, "next_url", None)
        if not next_url:
            return None
        qs = self.pixivApi.parse_qs(next_url) or {}
        raw = qs.get("max_bookmark_id")
        return str(raw) if raw else None

    def get_illust_list_by_uid(
        self,
        uid: str,
        offset: int = 0,
        fetch_all: bool = True,
        max_pages: int = 10,
    ) -> Tuple[List[Dict[str, Any]], bool, str, Optional[int]]:
        err = self._require_auth()
        if err:
            return [], False, err, None
        uid_str = str(uid or "").strip()
        if not uid_str.isdigit():
            return [], False, f"Invalid user ID: {uid_str}", None

        results: List[Dict[str, Any]] = []
        current_offset: Optional[int] = max(0, int(offset or 0))
        pages = 0

        while current_offset is not None and pages < max_pages:
            res = self.pixivApi.user_illusts(uid_str, type="illust", offset=current_offset)
            illusts = res.get("illusts") if hasattr(res, "get") else getattr(res, "illusts", None)
            if not illusts:
                break
            results.extend(self._parse_with_history(illusts))
            current_offset = self._extract_next_offset(res)
            pages += 1
            if not fetch_all:
                break

        if not results:
            return [], False, f"No illustrations found for user {uid_str}.", None
        return results, True, f"Found {len(results)} illustrations.", current_offset

    def get_illust_ranking(self, mode: str = "day", offset: int = 0) -> Tuple[List[Dict[str, Any]], bool, str, Optional[int]]:
        err = self._require_auth()
        if err:
            return [], False, err, None
        valid_modes = {
            "day", "week", "month", "day_male", "day_female",
            "week_original", "week_rookie", "day_manga", "day_r18",
            "day_male_r18", "day_female_r18", "week_r18", "week_r18g",
        }
        mode = (mode or "day").strip()
        if mode not in valid_modes:
            return [], False, f"Unsupported ranking mode: {mode}", None

        res = self.pixivApi.illust_ranking(mode=mode, offset=max(0, int(offset or 0)))
        illusts = res.get("illusts") if hasattr(res, "get") else getattr(res, "illusts", None)
        if not illusts:
            return [], False, f"Ranking retrieval failed for mode '{mode}'.", None
        return self._parse_with_history(illusts), True, f"Loaded {mode} ranking.", self._extract_next_offset(res)

    def get_trending_tags(self) -> Tuple[List[Dict[str, Any]], bool, str]:
        err = self._require_auth()
        if err:
            return [], False, err
        res = self.pixivApi.trending_tags_illust()
        tags = res.get("trend_tags") if hasattr(res, "get") else getattr(res, "trend_tags", None)
        if not tags:
            return [], False, "No trending tags available."
        return self.tagParser.parse(tags), True, "Loaded trending tags."

    def search_illust(
        self,
        word: str,
        search_target: str = "partial_match_for_tags",
        sort: str = "date_desc",
        duration: Optional[str] = None,
        search_ai_type: Optional[int] = None,
        offset: int = 0,
    ) -> Tuple[List[Dict[str, Any]], bool, str, Optional[int]]:
        err = self._require_auth()
        if err:
            return [], False, err, None
        cleaned_word = (word or "").strip()
        if not cleaned_word:
            return [], False, "Search keyword cannot be empty.", None

        allowed_targets = {"partial_match_for_tags", "exact_match_for_tags", "title_and_caption", "keyword"}
        if search_target not in allowed_targets:
            search_target = "partial_match_for_tags"
        allowed_sorts = {"date_desc", "date_asc", "popular_desc"}
        if sort not in allowed_sorts:
            sort = "date_desc"

        kwargs: Dict[str, Any] = {
            "word": cleaned_word,
            "search_target": search_target,
            "sort": sort,
            "offset": max(0, int(offset or 0)),
        }
        if duration in ("within_last_day", "within_last_week", "within_last_month"):
            kwargs["duration"] = duration
        if search_ai_type in (0, 1):
            kwargs["search_ai_type"] = search_ai_type

        res = self.pixivApi.search_illust(**kwargs)
        illusts = res.get("illusts") if hasattr(res, "get") else getattr(res, "illusts", None)
        if not illusts:
            return [], False, f"No results found for '{cleaned_word}'.", None
        return self._parse_with_history(illusts), True, f"Found {len(illusts)} results.", self._extract_next_offset(res)

    def get_user_bookmarks(
        self,
        uid: Optional[str] = None,
        restrict: str = "public",
        tag: Optional[str] = None,
        max_bookmark_id: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], bool, str, Optional[str]]:
        err = self._require_auth()
        if err:
            return [], False, err, None
        target_uid = str(uid or self.user_info.get("id") or "").strip()
        if not target_uid.isdigit():
            return [], False, "A valid numeric user ID is required for bookmarks.", None
        restrict = restrict if restrict in ("public", "private") else "public"
        res = self.pixivApi.user_bookmarks_illust(
            user_id=target_uid,
            restrict=restrict,
            tag=(tag or None),
            max_bookmark_id=(max_bookmark_id or None),
        )
        illusts = res.get("illusts") if hasattr(res, "get") else getattr(res, "illusts", None)
        if not illusts:
            return [], False, "No bookmarks found.", None
        return self._parse_with_history(illusts), True, f"Loaded {len(illusts)} bookmarks.", self._extract_next_bookmark_id(res)

    def get_user_following(
        self,
        restrict: str = "public",
        offset: int = 0,
    ) -> Tuple[List[Dict[str, Any]], bool, str, Optional[int]]:
        err = self._require_auth()
        if err:
            return [], False, err, None
        restrict = restrict if restrict in ("public", "private") else "public"
        res = self.pixivApi.illust_follow(restrict=restrict, offset=max(0, int(offset or 0)))
        illusts = res.get("illusts") if hasattr(res, "get") else getattr(res, "illusts", None)
        if not illusts:
            return [], False, "No following feed items found.", None
        return self._parse_with_history(illusts), True, f"Loaded {len(illusts)} following works.", self._extract_next_offset(res)

    def get_illust_download_url(self, illust_id: str) -> Tuple[List[Dict[str, Any]], bool, str]:
        err = self._require_auth()
        if err:
            return [], False, err
        iid_str = str(illust_id or "").strip()
        if not iid_str.isdigit():
            return [], False, f"Invalid illust ID: {iid_str}"
        res = self.pixivApi.illust_detail(iid_str)
        illust = res.get("illust") if hasattr(res, "get") else getattr(res, "illust", None)
        if not illust:
            return [], False, f"Illust {iid_str} not found."
        return self._parse_with_history([illust]), True, f"Loaded artwork {iid_str}."

    def _get_detail_dict(self, illust_id: int) -> Optional[Dict[str, Any]]:
        items, ok, _ = self.get_illust_download_url(str(illust_id))
        return items[0] if ok and items else None

    def get_ugoira_metadata(self, illust_id: int) -> Optional[Dict[str, Any]]:
        err = self._require_auth()
        if err:
            return None
        res = self.pixivApi.ugoira_metadata(int(illust_id))
        meta = res.get("ugoira_metadata") if hasattr(res, "get") else getattr(res, "ugoira_metadata", None)
        return dict(meta) if meta else None

    def fetch_pximg(self, url: str) -> Tuple[bytes, str]:
        """Download bytes from an allowlisted Pixiv CDN host with Referer header."""
        safe_url = validate_pximg_url(url)
        with self._http.get(
            safe_url,
            proxies=self.proxies or None,
            stream=True,
            allow_redirects=False,
            timeout=30,
        ) as resp:
            if resp.status_code != 200:
                raise RuntimeError(f"Pixiv CDN returned HTTP {resp.status_code}")
            content_type = resp.headers.get("Content-Type") or "application/octet-stream"
            chunks: List[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_PROXY_BYTES:
                    raise RuntimeError("Proxied asset exceeds maximum allowed size.")
                chunks.append(chunk)
            return b"".join(chunks), content_type

    def download_illust(self, iid: Any, url: str, file_name: str) -> Tuple[bool, str]:
        """Legacy single-item download wrapper backed by DownloadManager."""
        try:
            res = self.downloader.download_single({
                "id": int(iid),
                "title": file_name,
                "download_url": url,
                "original_urls": [url] if url else [],
            })
            if res["status"] == "skipped":
                return False, f"Illust {iid} already downloaded!"
            return True, res["files"][0] if res["files"] else "Downloaded"
        except Exception as exc:
            self.logger.warning("Legacy download failed for %s: %s", iid, exc)
            return False, f"Download illust failed: {exc}"

    def delete_history_entry(self, illust_id: int, delete_files: bool = False) -> bool:
        record = self.storage.delete_record(int(illust_id))
        if not record:
            return False
        if delete_files:
            for rel in record.get("files") or []:
                try:
                    path = resolve_safe_path(self.download_dir, rel)
                    if os.path.isfile(path):
                        os.remove(path)
                except (OSError, ValueError) as exc:
                    self.logger.warning("Could not remove file %s: %s", rel, exc)
        return True
