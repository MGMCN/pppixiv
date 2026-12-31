from typing import Any, Dict, List, Optional, Set

from .base import BaseParser


def pack_illust_url(illust_id) -> str:
    return f"https://www.pixiv.net/artworks/{illust_id}"


def _extract_original_urls(item: Dict[str, Any]) -> List[str]:
    meta_pages = item.get("meta_pages") or []
    if meta_pages:
        urls = []
        for page in meta_pages:
            img_urls = page.get("image_urls") or {}
            best = img_urls.get("original") or img_urls.get("large") or img_urls.get("medium")
            if best:
                urls.append(best)
        if urls:
            return urls

    meta_single = item.get("meta_single_page") or {}
    img_urls = item.get("image_urls") or {}
    best = meta_single.get("original_image_url") or img_urls.get("large") or img_urls.get("medium")
    return [best] if best else []


def _extract_tags(item: Dict[str, Any]) -> List[Dict[str, str]]:
    tags = []
    for raw in item.get("tags") or []:
        if isinstance(raw, str):
            tags.append({"name": raw, "translated_name": ""})
        elif isinstance(raw, dict):
            name = raw.get("name") or raw.get("tag") or ""
            if name:
                tags.append({"name": name, "translated_name": raw.get("translated_name") or ""})
    return tags


class IllustParser(BaseParser):
    def parse(self, data, downloaded_ids: Optional[Set[int]] = None) -> List[Dict[str, Any]]:
        result: List[Dict[str, Any]] = []
        seen_ids = downloaded_ids or set()
        for item in data or []:
            illust_id = int(item["id"])
            image_urls = item.get("image_urls") or {}
            user_raw = item.get("user") or {}
            original_urls = _extract_original_urls(item)
            primary_download = original_urls[0] if original_urls else image_urls.get("large") or ""
            illust_type = item.get("type") or "illust"
            page_count = int(item.get("page_count") or len(original_urls) or 1)
            medium_url = image_urls.get("medium") or image_urls.get("square_medium") or primary_download
            large_url = image_urls.get("large") or medium_url

            parsed = {
                # Legacy fields preserved for backward compatibility
                "id": illust_id,
                "title": item.get("title") or str(illust_id),
                "url": pack_illust_url(illust_id),
                "download_url": primary_download,
                # Rich metadata for previewing, filtering, and multi-page/Ugoira downloads
                "preview_url": medium_url,
                "medium_url": medium_url,
                "large_url": large_url,
                "original_urls": original_urls,
                "page_count": page_count,
                "type": illust_type,
                "is_ugoira": illust_type == "ugoira",
                "width": int(item.get("width") or 0),
                "height": int(item.get("height") or 0),
                "user": {
                    "id": user_raw.get("id"),
                    "name": user_raw.get("name") or "",
                    "account": user_raw.get("account") or "",
                },
                "tags": _extract_tags(item),
                "total_bookmarks": int(item.get("total_bookmarks") or 0),
                "total_view": int(item.get("total_view") or 0),
                "create_date": item.get("create_date") or "",
                "x_restrict": int(item.get("x_restrict") or 0),
                "illust_ai_type": int(item.get("illust_ai_type") or 0),
                "already_downloaded": illust_id in seen_ids,
            }
            result.append(parsed)
            self.logger.debug("Parsed illust id=%s pages=%s type=%s", illust_id, page_count, illust_type)
        return result
