import logging
import os

from flask import Flask

from router.pixiv_router import pixivServiceRouter
from router.static_router import staticServiceRouter
from services.pixiv import Pixiv


class App(Flask):
    def __init__(self, name: str, template_folder: str | None = None, static_folder: str | None = None):
        root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        super().__init__(
            name,
            template_folder=template_folder or os.path.join(root_dir, "templates"),
            static_folder=static_folder or os.path.join(root_dir, "static"),
        )
        self.myPixiv = None

    def init(self, config: dict) -> None:
        level_name = str(config.get("log_level") or "INFO").upper()
        level = getattr(logging, level_name, logging.INFO)
        self.logger.setLevel(level)

        self.myPixiv = Pixiv(
            service_name="pixiv",
            refresh_token=str(config.get("refresh_token") or ""),
            proxies=config.get("proxies") or {},
            download_dir=str(config.get("download_dir") or "./Illusts"),
            data_dir=str(config.get("data_dir") or "./data"),
            filename_template=str(config.get("filename_template") or "{author_name}/{title}_{id}"),
            max_workers=int(config.get("max_workers") or 4),
            ugoira_format=str(config.get("ugoira_format") or "gif"),
            interval=3500,
        )

        pixiv_router = pixivServiceRouter("pixiv_router", self.myPixiv)
        self.register_blueprint(pixiv_router.get_router())

        static_router = staticServiceRouter("static_router", download_dir=self.myPixiv.download_dir)
        self.register_blueprint(static_router.get_router())

        self.set_logger()

    def run_services(self):
        return self.myPixiv.start_pixiv_session()

    def set_logger(self) -> None:
        self.myPixiv.set_logger(self.logger)
