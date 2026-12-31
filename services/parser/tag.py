from .base import BaseParser


class TagParser(BaseParser):
    def parse(self, data, **kwargs):
        result = []
        for item in data or []:
            illust = item.get("illust") or {}
            img_urls = illust.get("image_urls") or {}
            result.append({
                "tag": item.get("tag") or "",
                "translated_tag": item.get("translated_name") or "",
                "preview_url": img_urls.get("square_medium") or img_urls.get("medium") or "",
            })
            self.logger.debug("Parsed trending tag=%s", item.get("tag"))
        return result
