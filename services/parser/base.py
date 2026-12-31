from abc import ABC, abstractmethod
import logging


class BaseParser(ABC):
    def __init__(self):
        self.logger = logging.getLogger(__name__)

    def set_logger(self, logger):
        if logger is not None:
            self.logger = logger

    @abstractmethod
    def parse(self, data, **kwargs):
        raise NotImplementedError
