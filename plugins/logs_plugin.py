# plugins/logs_plugin.py
"""
Component 2 — Logs Plugin (Container/Pod + Multi-GB File Tailing + Smart Pre-Filtering).

Reuses the existing 5G Core log intelligence modules:
  - app.parser.universal_parser.UniversalLogParser (UPF/3GPP, JSON, Syslog, KV, Generic)
  - app.classification.failure_classifier.FailureClassifier (CRASH_SIGNATURE, BINARY_DATA, TRUNCATED_LOG)
  - app.features.feature_engine.FeatureEngine (error_rate, log_rate, intervals, UPF callbacks)
  - plugins.runtime_driver.RuntimeDriver (Docker/Kubernetes container log fetching)

Key design properties:
  - Constant-memory reverse-seek file tailing (handles 5+ GB upf.log in milliseconds).
  - Pre-filters out noisy INFO/DEBUG lines and keeps only ERROR/WARN/FATAL/CRITICAL,
    exception/timeout keywords, and crash/binary signatures (capped at max_lines=50)
    so the AI Brain receives compact, high-signal evidence.
"""

import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.classification.failure_classifier import FailureClassifier
from app.features.feature_engine import FeatureEngine
from app.parser.universal_parser import UniversalLogParser
from config.loader import load_config
from plugins.base import BasePlugin
from plugins.runtime_driver import RuntimeDriver

DEFAULT_SEVERITIES = {"ERROR", "WARN", "WARNING", "FATAL", "CRITICAL", "EMERGENCY"}
KEYWORD_PATTERN = re.compile(
    r"\b(error|warn|fatal|critical|exception|timeout|timed out|segfault|segmentation fault|assert|panic|core dumped|crash|drop|reject|fail(?:ed|ure)?)\b",
    re.IGNORECASE,
)
CRASH_LOC_PATTERN = re.compile(r"((?:\.\./)?[\w./-]+\.(?:c|h|cpp|py|go|java):\d+)")
ANSI_ESCAPE_PATTERN = re.compile(r"\x1b\[[0-9;]*m")
NIRALOS_PIPE_PATTERN = re.compile(
    r"^(?P<svc>[\w.-]+)\s*[│|]\s*(?P<ts>\d{4}-\d{2}-\d{2}\s+\d{2}-\d{2}-\d{2}-\d{3})\s*[│|]\s*\[(?P<level>\w+)\]\s*\[(?P<comp>[^\]]+)\]\s*[│|]\s*(?P<msg>.*)$"
)


def tail_file_lines(file_path: str | Path, num_lines: int = 500, chunk_size: int = 65536) -> List[str]:
    """
    Memory-safe reverse-seek file tailer.
    Reads only the final chunks from EOF, so tailing a 5.5 GB log file takes milliseconds
    and uses O(chunk_size) RAM instead of loading the entire file.
    """
    path = Path(file_path)
    if not path.exists() or num_lines <= 0:
        return []

    file_size = path.stat().st_size
    if file_size == 0:
        return []

    buffer = b""
    pos = file_size

    with open(path, "rb") as f:
        while pos > 0 and buffer.count(b"\n") <= num_lines:
            read_size = min(chunk_size, pos)
            pos -= read_size
            f.seek(pos)
            buffer = f.read(read_size) + buffer

    lines = buffer.decode("utf-8", errors="ignore").splitlines()
    return lines[-num_lines:]


class LogsPlugin(BasePlugin):
    name = "logs_plugin"
    description = "Fetches and filters ERROR/WARN/FATAL/crash logs from Docker/K8s services or multi-GB log files."
    version = "1.0.0"

    def __init__(
        self,
        runtime_driver: Optional[RuntimeDriver] = None,
        logs_cfg: Optional[Dict[str, Any]] = None,
    ):
        cfg = logs_cfg if logs_cfg is not None else load_config("config.yaml").get("logs", {})
        self.default_log_path = cfg.get("default_log_path", "app/upf.log")
        self.time_window = int(cfg.get("time_window_seconds", 60))
        self.default_max_lines = int(cfg.get("max_filtered_lines", 50))
        configured_sevs = cfg.get("severity_filter", list(DEFAULT_SEVERITIES))
        self.default_severities = {s.upper() for s in configured_sevs}

        self.runtime_driver = runtime_driver if runtime_driver is not None else RuntimeDriver()
        self.parser = UniversalLogParser()
        self.classifier = FailureClassifier()
        self.feature_engine = FeatureEngine(time_window=self.time_window)

    # =========================================================================
    # BASE PLUGIN INTERFACE
    # =========================================================================

    def health_check(self) -> Dict[str, Any]:
        log_path = self._resolve_path(self.default_log_path)
        file_exists = log_path.exists()
        file_size = log_path.stat().st_size if file_exists else 0
        rt_health = self.runtime_driver.health_check()

        return {
            "plugin": self.name,
            "healthy": file_exists or rt_health.get("healthy", False),
            "mode": rt_health.get("mode", "file"),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "details": (
                f"Runtime mode='{rt_health.get('mode')}', "
                f"default_log='{self.default_log_path}' "
                f"({'exists, ' + str(round(file_size / (1024 * 1024), 2)) + ' MB' if file_exists else 'missing'})."
            ),
        }

    def run(
        self,
        service_name: Optional[str] = None,
        file_path: Optional[str] = None,
        tail: int = 500,
        max_lines: Optional[int] = None,
        severities: Optional[Sequence[str]] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        limit = int(max_lines) if max_lines is not None else self.default_max_lines
        if service_name:
            return self.fetch_service_logs(
                service_name=service_name,
                tail=int(tail),
                max_lines=limit,
                severities=severities,
            )
        return self.fetch_file_logs(
            file_path=file_path or self.default_log_path,
            tail=int(tail),
            max_lines=limit,
            severities=severities,
        )

    # =========================================================================
    # PUBLIC LOG FETCHING & ANALYSIS
    # =========================================================================

    def fetch_service_logs(
        self,
        service_name: str,
        tail: int = 500,
        max_lines: int = 50,
        severities: Optional[Sequence[str]] = None,
        since: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Pull recent (or incremental since=<unix_ts>) logs from Docker/K8s and filter them."""
        raw_resp = self.runtime_driver.get_service_logs(service_name=service_name, tail=tail, since=since)
        if raw_resp.get("status") != "ok":
            return self._envelope(
                status="error",
                mode=self.runtime_driver.active_mode,
                error=raw_resp.get("error", f"Failed to fetch logs for '{service_name}'"),
            )

        lines = (raw_resp.get("data") or {}).get("lines", [])
        analyzed = self.analyze_lines(lines=lines, max_lines=max_lines, severities=severities)
        analyzed["source"] = f"runtime:{service_name}"
        return self._envelope(status="ok", mode=self.runtime_driver.active_mode, data=analyzed)

    def fetch_file_logs(
        self,
        file_path: Optional[str] = None,
        tail: int = 500,
        max_lines: int = 50,
        severities: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Tail the end of a local log file safely (even multi-GB files) and filter them."""
        target = self._resolve_path(file_path or self.default_log_path)
        if not target.exists():
            return self._envelope(
                status="error",
                mode="file",
                error=f"Log file not found: {target}",
            )

        lines = tail_file_lines(target, num_lines=tail)
        analyzed = self.analyze_lines(lines=lines, max_lines=max_lines, severities=severities)
        analyzed["source"] = f"file:{target.name}"
        analyzed["file_size_bytes"] = target.stat().st_size
        return self._envelope(status="ok", mode="file", data=analyzed)

    # =========================================================================
    # CORE PARSING, CLASSIFICATION & PRE-FILTERING
    # =========================================================================

    def analyze_lines(
        self,
        lines: Sequence[str],
        max_lines: int = 50,
        severities: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        allowed_sevs = {s.upper() for s in severities} if severities else self.default_severities

        parsed_logs: List[Dict[str, Any]] = []
        filtered_events: List[Dict[str, Any]] = []
        crash_locations: List[str] = []
        failure_stats = {
            "CRASH_SIGNATURE": 0,
            "BINARY_DATA": 0,
            "TRUNCATED_LOG": 0,
            "UNKNOWN_FORMAT": 0,
        }

        scanned = 0
        for raw_line in lines:
            line_str = (raw_line or "").strip()
            if not line_str:
                continue
            scanned += 1

            # Strip ANSI color escape codes before parsing (preserves NUL/binary bytes for corruption detection)
            clean_line = ANSI_ESCAPE_PATTERN.sub("", line_str).strip()
            parsed = self.parser.parse(clean_line)
            if not parsed:
                m_pipe = NIRALOS_PIPE_PATTERN.match(clean_line)
                if m_pipe:
                    try:
                        ts_dt = datetime.strptime(m_pipe.group("ts"), "%Y-%m-%d %H-%M-%S-%f")
                    except ValueError:
                        ts_dt = datetime.now(timezone.utc)
                    parsed = {
                        "timestamp": ts_dt,
                        "format": "NIRALOS_PIPE",
                        "system": m_pipe.group("svc").strip(),
                        "component": m_pipe.group("comp").strip(),
                        "level": m_pipe.group("level").strip().upper(),
                        "message": m_pipe.group("msg").strip(),
                    }

            if parsed:
                parsed_logs.append(parsed)
                level = str(parsed.get("level", "INFO")).upper()
                msg = str(parsed.get("message", ""))

                is_high_severity = level in allowed_sevs
                has_error_keyword = bool(KEYWORD_PATTERN.search(msg))

                if is_high_severity or has_error_keyword:
                    ts = parsed.get("timestamp")
                    ts_str = ts.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] if isinstance(ts, datetime) else str(ts)
                    self._collect_crash_locations(msg, crash_locations)
                    filtered_events.append({
                        "timestamp": ts_str,
                        "format": parsed.get("format", "UNKNOWN"),
                        "system": parsed.get("system", "SYSTEM"),
                        "component": parsed.get("component", "CORE"),
                        "level": level,
                        "message": msg[:400],
                    })
            else:
                ftype = self.classifier.classify(line_str)
                if ftype in failure_stats:
                    failure_stats[ftype] += 1

                if ftype in ("CRASH_SIGNATURE", "BINARY_DATA", "TRUNCATED_LOG"):
                    self._collect_crash_locations(line_str, crash_locations)
                    display_msg = (
                        f"<BINARY_CORRUPTION len={len(line_str)} nul_bytes={line_str.count(chr(0))}>"
                        if ftype == "BINARY_DATA"
                        else line_str[:400]
                    )
                    filtered_events.append({
                        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                        "format": "UNPARSED",
                        "system": "UNKNOWN",
                        "component": ftype,
                        "level": "CRITICAL" if ftype == "CRASH_SIGNATURE" else "ERROR",
                        "message": display_msg,
                    })

        # Extract telemetry features using existing FeatureEngine
        features = self.feature_engine.extract(parsed_logs)
        unparsed_total = sum(failure_stats.values())
        features["unparsed_logs"] = unparsed_total
        features["parse_error_rate"] = round(unparsed_total / scanned, 4) if scanned else 0.0
        features["crash_signatures"] = failure_stats["CRASH_SIGNATURE"]
        features["binary_failures"] = failure_stats["BINARY_DATA"]
        features["truncated_logs"] = failure_stats["TRUNCATED_LOG"]
        features["crash_detected"] = (
            1 if (failure_stats["CRASH_SIGNATURE"] > 0 or failure_stats["BINARY_DATA"] > 20) else 0
        )

        # Keep only the most recent `max_lines` high-signal events for LLM/API consumption
        capped_events = filtered_events[-max_lines:] if max_lines > 0 else []

        return {
            "total_scanned": scanned,
            "parsed_count": len(parsed_logs),
            "unparsed_count": unparsed_total,
            "filtered_total": len(filtered_events),
            "returned_count": len(capped_events),
            "crash_detected": bool(features["crash_detected"]),
            "crash_locations": crash_locations[:10],
            "summary_metrics": {
                "error_count": features.get("error_count", 0),
                "warn_count": features.get("warn_count", 0),
                "info_count": features.get("info_count", 0),
                "error_rate": round(features.get("error_rate", 0.0), 4),
                "parse_error_rate": features["parse_error_rate"],
                "log_rate": round(features.get("log_rate", 0.0), 2),
                "avg_log_interval_ms": round(features.get("avg_log_interval", 0.0) * 1000, 2),
                "threshold_event_count": features.get("threshold_event_count", 0),
                "failure_breakdown": failure_stats,
            },
            "events": capped_events,
        }

    def _collect_crash_locations(self, text: str, bucket: List[str]) -> None:
        for match in CRASH_LOC_PATTERN.findall(text):
            if match not in bucket:
                bucket.append(match)

    def _resolve_path(self, path_str: str) -> Path:
        p = Path(path_str)
        if not p.is_absolute():
            p = PROJECT_ROOT / p
        return p


if __name__ == "__main__":
    import json

    plugin = LogsPlugin()
    print("=== LOGS PLUGIN HEALTH ===")
    print(json.dumps(plugin.health_check(), indent=2))

    print("\n=== SERVICE LOGS (niralos-upf-01, filtered) ===")
    svc_resp = plugin.fetch_service_logs("niralos-upf-01", tail=200, max_lines=5)
    print(json.dumps(svc_resp, indent=2))

    print("\n=== FILE LOGS (tailing app/upf.log) ===")
    file_resp = plugin.fetch_file_logs(tail=200, max_lines=5)
    print(json.dumps(file_resp, indent=2))
