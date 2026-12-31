import logging
from typing import Optional


class BaseRouter:
    def __init__(self, router_name: str):
        self.routerName = router_name
        self.router = None
        self.service_api = None
        self.logger: Optional[logging.Logger] = None

    def register_routes(self) -> None:
        return

    def get_router(self):
        return self.router

    def set_service_api(self, service_api) -> None:
        self.service_api = service_api

    def set_logger(self, logger: logging.Logger) -> None:
        self.logger = logger
