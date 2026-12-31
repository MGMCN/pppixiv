import os

from flask import Blueprint, send_from_directory

from .base import BaseRouter


class staticServiceRouter(BaseRouter):
    def __init__(self, router_name: str, download_dir: str = "./Illusts"):
        super().__init__(router_name=router_name)
        self.download_dir = os.path.abspath(download_dir)
        self.router = Blueprint(router_name, __name__)
        self.register_routes()

    def register_routes(self) -> None:
        @self.router.route("/")
        def index():
            return "pppixiv is running. Visit /dashboard for the web interface."

        @self.router.route("/Illusts/<path:path>")
        def send_illusts(path: str):
            return send_from_directory(self.download_dir, path)
