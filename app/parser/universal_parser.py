# app/parser/universal_parser.py

import json
import re
from datetime import datetime
from app.parser.base_parser import BaseParser
from app.parser.upf_parser import UPFParser


class UniversalLogParser(BaseParser):
    """
    Universal Log Parser Engine supporting auto-format detection:
    1. JSON Log Format
    2. 5G Core / UPF Format (Niralos/open5gs)
    3. Syslog (RFC3164 / RFC5424)
    4. Key-Value Log Format (time=... level=... msg=...)
    5. Standard Generic Timestamped Logs (Log4j, Python, Go, Systemd)
    """

    def __init__(self):
        self.upf_parser = UPFParser()

        # Generic Timestamp + Level + Message Regex
        self.generic_pattern = re.compile(
            r'^(?P<timestamp>\d{4}[-/.]\d{2}[-/.]\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?Z?)'
            r'\s*(?:\[(?P<system>[^\]]+)\])?'
            r'\s*(?:\[(?P<component>[^\]]+)\])?'
            r'\s*\[?(?P<level>EMERGENCY|FATAL|CRITICAL|ERROR|WARN|WARNING|INFO|DEBUG|TRACE)\]?:?'
            r'\s*(?P<message>.*)$',
            re.IGNORECASE
        )

        # Syslog Pattern (e.g., Mar 17 05:10:30 hostname app[1234]: message)
        self.syslog_pattern = re.compile(
            r'^(?:<(?P<pri>\d+)>)?'
            r'(?P<timestamp>[A-Z][a-z]{2}\s+\d+\s+\d{2}:\d{2}:\d{2})\s+'
            r'(?P<host>\S+)\s+'
            r'(?P<app>[^\[:\s]+)(?:\[(?P<pid>\d+)\])?:\s*'
            r'(?P<message>.*)$'
        )

        # Key-Value Pair Extractor
        self.kv_pattern = re.compile(r'(\w+)=(?:"([^"]*)"|(\S+))')

    def parse(self, line: str) -> dict:
        if not line:
            return None

        line_str = line.strip()
        if not line_str:
            return None

        # 1. Try JSON Log Parser
        if line_str.startswith("{") and line_str.endswith("}"):
            parsed = self._parse_json(line_str)
            if parsed:
                return parsed

        # 2. Try UPF / 3GPP Specific Parser
        parsed_upf = self.upf_parser.parse(line_str)
        if parsed_upf:
            return parsed_upf

        # 3. Try Key-Value Format
        if "=" in line_str and ("level=" in line_str.lower() or "msg=" in line_str.lower()):
            parsed_kv = self._parse_key_value(line_str)
            if parsed_kv:
                return parsed_kv

        # 4. Try Generic Timestamped Format
        match_generic = self.generic_pattern.match(line_str)
        if match_generic:
            return self._build_from_generic(match_generic.groupdict(), line_str)

        # 5. Try Syslog Format
        match_syslog = self.syslog_pattern.match(line_str)
        if match_syslog:
            return self._build_from_syslog(match_syslog.groupdict(), line_str)

        # 6. Fallback: Extract level if present, set message as entire line
        return self._parse_fallback(line_str)

    def _parse_json(self, line: str) -> dict:
        try:
            data = json.loads(line)
            if not isinstance(data, dict):
                return None

            # Extract fields with alias fallback
            msg = data.get("message") or data.get("msg") or data.get("log") or data.get("text") or str(data)
            level = str(data.get("level") or data.get("severity") or data.get("loglevel") or "INFO").upper()
            component = str(data.get("component") or data.get("logger") or data.get("service") or data.get("module") or "UNKNOWN").upper()
            system = str(data.get("system") or data.get("host") or data.get("app") or data.get("node") or "SYSTEM")

            ts_val = data.get("timestamp") or data.get("time") or data.get("@timestamp") or data.get("datetime")
            ts = self._parse_timestamp_str(str(ts_val)) if ts_val else datetime.now()

            return {
                "timestamp": ts,
                "system": system,
                "component": component,
                "level": level,
                "message": str(msg),
                "format": "JSON"
            }
        except Exception:
            return None

    def _parse_key_value(self, line: str) -> dict:
        try:
            matches = self.kv_pattern.findall(line)
            if not matches:
                return None

            kv = {}
            for key, val_quoted, val_unquoted in matches:
                val = val_quoted if val_quoted != "" else val_unquoted
                kv[key.lower()] = val

            msg = kv.get("msg") or kv.get("message") or line
            level = str(kv.get("level") or kv.get("severity") or "INFO").upper()
            component = str(kv.get("component") or kv.get("service") or kv.get("logger") or "UNKNOWN").upper()
            system = str(kv.get("system") or kv.get("host") or "SYSTEM")

            ts_val = kv.get("time") or kv.get("ts") or kv.get("timestamp")
            ts = self._parse_timestamp_str(ts_val) if ts_val else datetime.now()

            return {
                "timestamp": ts,
                "system": system,
                "component": component,
                "level": level,
                "message": str(msg),
                "format": "KEY_VALUE"
            }
        except Exception:
            return None

    def _build_from_generic(self, groups: dict, raw_line: str) -> dict:
        ts = self._parse_timestamp_str(groups.get("timestamp"))
        level = (groups.get("level") or "INFO").upper()
        if level == "WARNING":
            level = "WARN"

        return {
            "timestamp": ts,
            "system": groups.get("system") or "SYSTEM",
            "component": (groups.get("component") or "CORE").upper(),
            "level": level,
            "message": groups.get("message") or raw_line,
            "format": "GENERIC_LOG"
        }

    def _build_from_syslog(self, groups: dict, raw_line: str) -> dict:
        ts = self._parse_timestamp_str(groups.get("timestamp"))
        msg = groups.get("message") or raw_line
        
        # Detect level from syslog message content if available
        level = "INFO"
        msg_upper = msg.upper()
        if "ERROR" in msg_upper or "FAIL" in msg_upper or "FATAL" in msg_upper:
            level = "ERROR"
        elif "WARN" in msg_upper:
            level = "WARN"

        return {
            "timestamp": ts,
            "system": groups.get("host") or "SYSLOG",
            "component": (groups.get("app") or "SYSTEM").upper(),
            "level": level,
            "message": msg,
            "format": "SYSLOG"
        }

    def _parse_fallback(self, line: str) -> dict:
        # Check if line has obvious log level indicators
        line_upper = line.upper()
        level = None
        for l in ["CRITICAL", "FATAL", "ERROR", "WARN", "WARNING", "INFO", "DEBUG"]:
            if f"[{l}]" in line_upper or f" {l}:" in line_upper or f" {l} " in line_upper:
                level = "WARN" if l == "WARNING" else l
                break

        if not level:
            # Cannot identify format
            return None

        return {
            "timestamp": datetime.now(),
            "system": "UNKNOWN",
            "component": "UNKNOWN",
            "level": level,
            "message": line,
            "format": "FALLBACK"
        }

    def _parse_timestamp_str(self, ts_str: str) -> datetime:
        if not ts_str:
            return datetime.now()

        ts_clean = str(ts_str).strip()

        # Standard formats to try
        formats = [
            "%Y-%m-%d %H:%M:%S.%f",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%dT%H:%M:%S.%fZ",
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%dT%H:%M:%S",
            "%Y/%m/%d %H:%M:%S",
            "%b %d %H:%M:%S",
        ]

        for fmt in formats:
            try:
                parsed_dt = datetime.strptime(ts_clean, fmt)
                if fmt == "%b %d %H:%M:%S":
                    parsed_dt = parsed_dt.replace(year=datetime.now().year)
                return parsed_dt
            except ValueError:
                pass

        # Try date replacement for microsecond format like 05-10-30-794
        try:
            fixed = ts_clean.replace('-', ':', 2).replace('-', '.', 1)
            return datetime.strptime(fixed, "%Y-%m-%d %H:%M:%S.%f")
        except Exception:
            pass

        return datetime.now()
