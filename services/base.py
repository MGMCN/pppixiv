import logging
from typing import Optional


class BaseService:
    def __init__(self, service_name: str):
        self.serviceName = service_name
        self.logger: Optional[logging.Logger] = None

    def set_logger(self, logger: logging.Logger) -> None:
        self.logger = logger

    def get_service_name(self) -> str:
        return self.serviceName
