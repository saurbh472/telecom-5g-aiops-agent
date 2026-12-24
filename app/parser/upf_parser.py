# app/parser/upf_parser.py

import re
from datetime import datetime
from app.parser.base_parser import BaseParser


class UPFParser(BaseParser):

    def __init__(self):
        self.pattern = re.compile(
            r'(?P<date>\d{4}-\d{2}-\d{2})\s+'
            r'(?P<time>\d{2}-\d{2}-\d{2}-\d{3}):\s+'
            r'\[(?P<system>.*?)\]\s+'
            r'\[(?P<component>.*?)\]\s+'
            r'\[(?P<level>.*?)\]:\s+'
            r'(?P<message>.*)',
            re.IGNORECASE
        )

    def parse(self, line: str) -> dict:
        if not line:
            return None

        match = self.pattern.match(line)

        if not match:
            return None

        data = match.groupdict()

        # Fix timestamp format 05-10-30-794 -> 05:10:30.794
        try:
            time_part = data["time"]
            time_fixed = time_part.replace('-', ':', 2).replace('-', '.', 1)
            timestamp_str = f"{data['date']} {time_fixed}"
            timestamp = datetime.strptime(timestamp_str, "%Y-%m-%d %H:%M:%S.%f")
        except Exception:
            timestamp = datetime.now()

        return {
            "timestamp": timestamp,
            "system": data["system"],
            "component": data["component"].upper(),
            "level": data["level"].upper(),
            "message": data["message"],
            "format": "UPF_3GPP"
        }