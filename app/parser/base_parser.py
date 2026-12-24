# app/parser/base_parser.py

from abc import ABC, abstractmethod

class BaseParser(ABC):

    @abstractmethod
    def parse(self, line: str) -> dict:
        """
        Must return:
        {
            "timestamp": datetime or None,
            "system": str,
            "component": str,
            "level": str,
            "message": str,
            "format": str
        }
        or None if parsing failed.
        """
        pass