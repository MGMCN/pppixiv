import json
import logging
import os
from typing import Dict, Optional

from dotenv import load_dotenv

logger = logging.getLogger(__name__)


def build_proxies(http_proxy: Optional[str], https_proxy: Optional[str]) -> Dict[str, str]:
    proxies: Dict[str, str] = {}
    if http_proxy:
        proxies["http"] = http_proxy.strip()
    if https_proxy:
        proxies["https"] = https_proxy.strip()
    elif http_proxy:
        proxies["https"] = http_proxy.strip()
    return proxies


def load_persisted_token(data_dir: str) -> Optional[str]:
    token_path = os.path.join(data_dir, "token.json")
    if not os.path.exists(token_path):
        return None
    try:
        with open(token_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        token = data.get("refresh_token")
        return token.strip() if isinstance(token, str) and token.strip() else None
    except (OSError, ValueError) as exc:
        logger.warning("Failed to read persisted token file: %s", exc)
        return None


def save_persisted_token(data_dir: str, refresh_token: str) -> str:
    os.makedirs(data_dir, exist_ok=True)
    token_path = os.path.join(data_dir, "token.json")
    tmp_path = f"{token_path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump({"refresh_token": refresh_token.strip()}, fh)
    try:
        os.chmod(tmp_path, 0o600)
    except OSError:
        pass
    os.replace(tmp_path, token_path)
    return token_path


class Config:
    def __init__(self):
        load_dotenv(verbose=False)
        self.config: Dict[str, object] = {}

    def load_dotenv(self) -> None:
        data_dir = os.path.abspath(os.getenv("DATA_DIR") or "./data")
        download_dir = os.path.abspath(os.getenv("DOWNLOAD_DIR") or "./Illusts")
        http_proxy = os.getenv("HTTP_PROXY") or os.getenv("http_proxy") or ""
        https_proxy = os.getenv("HTTPS_PROXY") or os.getenv("https_proxy") or ""

        env_token = (os.getenv("PIXIV_REFRESH_TOKEN") or os.getenv("refresh_token") or "").strip()
        refresh_token = env_token or load_persisted_token(data_dir) or ""

        if (os.getenv("username") or os.getenv("password")) and not refresh_token:
            logger.warning(
                "Deprecated username/password env vars detected. Password login via chromedriver "
                "was removed; configure PIXIV_REFRESH_TOKEN via auth_helper.py or the Web UI setup modal."
            )

        try:
            port = int(os.getenv("PORT") or os.getenv("port") or 5000)
        except ValueError:
            port = 5000

        try:
            max_workers = max(1, min(8, int(os.getenv("MAX_WORKERS") or 4)))
        except ValueError:
            max_workers = 4

        ugoira_format = (os.getenv("UGOIRA_FORMAT") or "gif").strip().lower()
        if ugoira_format not in ("gif", "webp"):
            ugoira_format = "gif"

        self.config = {
            "port": port,
            "refresh_token": refresh_token,
            "http_proxy": http_proxy.strip(),
            "https_proxy": https_proxy.strip(),
            "proxies": build_proxies(http_proxy, https_proxy),
            "download_dir": download_dir,
            "data_dir": data_dir,
            "filename_template": (os.getenv("FILENAME_TEMPLATE") or "{author_name}/{title}_{id}").strip(),
            "max_workers": max_workers,
            "ugoira_format": ugoira_format,
            "log_level": (os.getenv("LOG_LEVEL") or "INFO").strip().upper(),
        }

    def get_config(self) -> Dict[str, object]:
        return self.config
