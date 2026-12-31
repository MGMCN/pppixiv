from .base import BaseParser
from .illust import IllustParser
from .tag import TagParser


class ParserFactory:
    @staticmethod
    def create_parser(parser_type: str) -> BaseParser:
        match parser_type:
            case "tags":
                return TagParser()
            case "illusts":
                return IllustParser()
            case _:
                raise ValueError(f"Unsupported parser type: {parser_type}")
