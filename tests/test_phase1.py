import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auth_helper import create_pkce_session, extract_code
from services.downloader import (
    DownloadManager,
    build_relative_path,
    convert_ugoira_zip_to_animation,
    guess_extension,
    resolve_safe_path,
    sanitize_filename_segment,
)
from services.parser.parser_factory import ParserFactory
from services.storage import StorageService

try:
    from services.pixiv import validate_pximg_url
    HAS_PIXIV_DEPS = True
except ModuleNotFoundError:
    HAS_PIXIV_DEPS = False

try:
    from PIL import Image
    HAS_PILLOW = True
except ModuleNotFoundError:
    HAS_PILLOW = False

try:
    import flask  # noqa: F401
    HAS_FLASK = True
except ModuleNotFoundError:
    HAS_FLASK = False


class TestPkceHelper(unittest.TestCase):
    def test_create_pkce_session_fields(self):
        sess = create_pkce_session()
        self.assertIn("code_verifier", sess)
        self.assertIn("code_challenge", sess)
        self.assertIn("login_url", sess)
        qs = parse_qs(urlparse(sess["login_url"]).query)
        self.assertEqual(qs["code_challenge_method"], ["S256"])
        self.assertEqual(qs["code_challenge"], [sess["code_challenge"]])
        self.assertGreaterEqual(len(sess["code_verifier"]), 40)

    def test_extract_code(self):
        self.assertEqual(extract_code("abc123"), "abc123")
        url = "https://app-api.pixiv.net/web/v1/users/auth/pixiv/callback?code=my_code_99&via=login"
        self.assertEqual(extract_code(url), "my_code_99")
        with self.assertRaises(ValueError):
            extract_code("https://app-api.pixiv.net/web/v1/users/auth/pixiv/callback?state=none")
        with self.assertRaises(ValueError):
            extract_code("   ")


class TestParsers(unittest.TestCase):
    def test_illust_parser_multipage_and_legacy_fields(self):
        parser = ParserFactory.create_parser("illusts")
        raw = [
            {
                "id": 123456,
                "title": "Sample Artwork",
                "type": "illust",
                "page_count": 2,
                "width": 1200,
                "height": 1800,
                "image_urls": {"medium": "https://i.pximg.net/m.jpg", "large": "https://i.pximg.net/l.jpg"},
                "meta_pages": [
                    {"image_urls": {"original": "https://i.pximg.net/p0.png"}},
                    {"image_urls": {"original": "https://i.pximg.net/p1.png"}},
                ],
                "user": {"id": 42, "name": "Artist", "account": "artist_acc"},
                "tags": [{"name": "landscape", "translated_name": "scenery"}],
                "total_bookmarks": 500,
                "total_view": 2000,
                "x_restrict": 0,
                "illust_ai_type": 1,
            }
        ]
        parsed = parser.parse(raw, downloaded_ids={123456})
        self.assertEqual(len(parsed), 1)
        item = parsed[0]
        self.assertEqual(item["id"], 123456)
        self.assertEqual(item["url"], "https://www.pixiv.net/artworks/123456")
        self.assertEqual(item["download_url"], "https://i.pximg.net/p0.png")
        self.assertEqual(item["original_urls"], ["https://i.pximg.net/p0.png", "https://i.pximg.net/p1.png"])
        self.assertEqual(item["preview_url"], "https://i.pximg.net/m.jpg")
        self.assertTrue(item["already_downloaded"])

    def test_tag_parser(self):
        parser = ParserFactory.create_parser("tags")
        res = parser.parse([{"tag": "eva", "translated_name": "Evangelion", "illust": {"image_urls": {"square_medium": "https://i.pximg.net/t.jpg"}}}])
        self.assertEqual(res[0]["tag"], "eva")
        self.assertEqual(res[0]["translated_tag"], "Evangelion")
        self.assertEqual(res[0]["preview_url"], "https://i.pximg.net/t.jpg")


class TestPathSafetyAndStorage(unittest.TestCase):
    def test_sanitize_and_traversal_blocking(self):
        self.assertNotIn("..", sanitize_filename_segment("../../etc/passwd"))
        self.assertEqual(guess_extension("https://i.pximg.net/a/b/123_p0.png?x=1"), ".png")
        rel = build_relative_path("{author_name}/{title}_{id}", 99, "Hello/World", 7, "../evil", page=1, ext=".png", multi_page=True)
        self.assertTrue(rel.endswith("_99_p1.png"))
        with tempfile.TemporaryDirectory() as tmp:
            safe = resolve_safe_path(tmp, rel)
            self.assertEqual(os.path.commonpath([os.path.abspath(tmp), safe]), os.path.abspath(tmp))
            with self.assertRaises(ValueError):
                resolve_safe_path(tmp, "../../escape.jpg")

    def test_storage_crud_and_dedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = StorageService(os.path.join(tmp, "pppixiv.db"))
            self.assertFalse(store.is_downloaded(101))
            store.record_download(
                illust_id=101,
                title="Starlight",
                files=["Artist/Starlight_101.png"],
                author_id=9,
                author_name="Artist",
                tags=["night", "stars"],
                total_bookmarks=88,
            )
            self.assertTrue(store.is_downloaded(101))
            self.assertEqual(store.get_downloaded_ids([101, 102]), {101})
            hist = store.list_history(query="Star")
            self.assertEqual(hist["total"], 1)
            self.assertEqual(store.get_stats(), {"artworks": 1, "pages": 1, "artists": 1})
            deleted = store.delete_record(101)
            self.assertIsNotNone(deleted)
            self.assertFalse(store.is_downloaded(101))


class TestDownloadManager(unittest.TestCase):
    def test_concurrent_batch_and_dedup_and_sse(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = StorageService(os.path.join(tmp, "db.sqlite3"))
            dl_dir = os.path.join(tmp, "Illusts")
            calls = []

            def fake_fetch(url: str):
                calls.append(url)
                return b"fake-img-bytes", "image/png"

            mgr = DownloadManager(download_dir=dl_dir, storage=store, fetch_bytes_fn=fake_fetch, max_workers=2)
            items = [
                {"id": 1, "title": "One", "user": {"id": 10, "name": "A"}, "original_urls": ["https://i.pximg.net/1.png"]},
                {"id": 2, "title": "Two", "user": {"id": 10, "name": "A"}, "original_urls": ["https://i.pximg.net/2_p0.png", "https://i.pximg.net/2_p1.png"]},
            ]
            task = mgr.enqueue_batch(items)
            events = list(mgr.subscribe(task["id"]))
            self.assertTrue(any(ev == "done" for ev, _ in events))
            final = mgr.get_task(task["id"])
            self.assertEqual(final["succeeded"], 2)
            self.assertEqual(final["failed"], 0)
            self.assertEqual(len(calls), 3)

            # Re-running the same item should skip via SQLite + disk check.
            res2 = mgr.download_single(items[0])
            self.assertEqual(res2["status"], "skipped")
            self.assertEqual(len(calls), 3)

    @unittest.skipUnless(HAS_PILLOW, "Pillow not installed")
    def test_ugoira_conversion_gif_and_webp(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, color in [("000000.jpg", (255, 0, 0)), ("000001.jpg", (0, 128, 255))]:
                img = Image.new("RGB", (16, 16), color)
                ib = io.BytesIO()
                img.save(ib, format="JPEG")
                zf.writestr(name, ib.getvalue())
        frames = [{"file": "000000.jpg", "delay": 80}, {"file": "000001.jpg", "delay": 120}]
        gif_bytes, gif_ext = convert_ugoira_zip_to_animation(buf.getvalue(), frames, "gif")
        self.assertEqual(gif_ext, ".gif")
        self.assertTrue(gif_bytes.startswith(b"GIF"))
        webp_bytes, webp_ext = convert_ugoira_zip_to_animation(buf.getvalue(), frames, "webp")
        self.assertEqual(webp_ext, ".webp")
        self.assertIn(b"WEBP", webp_bytes[:16])


@unittest.skipUnless(HAS_PIXIV_DEPS, "pixivpy3/requests not installed")
class TestProxySsrfGuard(unittest.TestCase):
    def test_validate_pximg_url(self):
        self.assertEqual(validate_pximg_url("https://i.pximg.net/img-original/1.png"), "https://i.pximg.net/img-original/1.png")
        for bad in (
            "http://i.pximg.net/img-original/1.png",
            "https://evil.example.com/1.png",
            "https://127.0.0.1/admin",
            "https://169.254.169.254/latest/meta-data/",
            "https://user:pass@i.pximg.net/1.png",
            "https://i.pximg.net:8443/1.png",
        ):
            with self.assertRaises(ValueError, msg=bad):
                validate_pximg_url(bad)


@unittest.skipUnless(HAS_FLASK and HAS_PIXIV_DEPS, "Flask/pixivpy3 not installed")
class TestFlaskRoutes(unittest.TestCase):
    def test_health_status_and_ssrf_proxy(self):
        from app.app import App

        with tempfile.TemporaryDirectory() as tmp:
            application = App("test_pppixiv")
            application.init({
                "port": 5000,
                "refresh_token": "",
                "proxies": {},
                "download_dir": os.path.join(tmp, "Illusts"),
                "data_dir": os.path.join(tmp, "data"),
                "filename_template": "{author_name}/{title}_{id}",
                "max_workers": 2,
                "ugoira_format": "gif",
                "log_level": "ERROR",
            })
            client = application.test_client()
            self.assertEqual(client.get("/health").status_code, 200)
            st = client.get("/api/status").get_json()
            self.assertTrue(st["needs_auth"])
            self.assertEqual(client.get("/api/proxyImage?url=https://127.0.0.1/secret").status_code, 400)
            self.assertEqual(client.get("/api/history").get_json()["total"], 0)
            self.assertEqual(client.post("/api/auth/pkce/start").get_json()["status"], 1)


if __name__ == "__main__":
    unittest.main()
