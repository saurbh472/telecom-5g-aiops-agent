# tests/test_phase2.py
"""Thorough verification suite for Phase 2 (LogsPlugin, O(1) multi-GB tailing, parser fixes)."""

import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.parser.universal_parser import UniversalLogParser
from plugins.base import BasePlugin
from plugins.logs_plugin import LogsPlugin, tail_file_lines


def test_syslog_year_fix():
    parser = UniversalLogParser()
    res = parser.parse("Mar 17 05:10:30 node-01 amf[4512]: [ERROR] Registration rejection for SUPI imsi-001010000000001")
    assert res is not None
    assert res["format"] == "SYSLOG"
    assert res["timestamp"].year == datetime.now().year
    assert res["level"] == "ERROR"


def test_tail_file_lines_fast_on_5gb_upf_log():
    upf_log = PROJECT_ROOT / "app" / "upf.log"
    if not upf_log.exists():
        return

    t0 = time.perf_counter()
    lines = tail_file_lines(upf_log, num_lines=100)
    elapsed = time.perf_counter() - t0

    assert len(lines) <= 100
    assert len(lines) > 0
    # Must complete in well under 2 seconds even on a 5.5 GB file
    assert elapsed < 2.0, f"Tailing 5.5GB file took too long: {elapsed:.2f}s"


def test_logs_plugin_health_and_interface():
    plugin = LogsPlugin()
    assert isinstance(plugin, BasePlugin)

    hc = plugin.health_check()
    assert hc["plugin"] == "logs_plugin"
    assert hc["healthy"] is True


def test_logs_plugin_smart_filtering_and_capping():
    plugin = LogsPlugin()
    sample_lines = [
        # Noisy INFO lines (should be dropped)
        "2026-03-17 05-10-30-794: [niralos] [upf] [INFO]: upf_time_threshold_cb() triggered! urr=0x7fc2318e9b00 (../src/upf/context.c:855)",
        "2026-03-17 05-10-30-795: [niralos] [upf] [INFO]: Heartbeat ok",
        '{"timestamp": "2026-03-17 05:12:00", "level": "INFO", "system": "5gcore", "component": "SMF", "message": "Periodic metrics synced"}',
        # High-signal lines (should be kept)
        "2026-03-17 05-10-30-919: [niralos] [upf] [Error]: error in upf_time_crash (../src/upf/gtp-path.c:412)",
        '{"timestamp": "2026-03-17 05:12:01", "level": "ERROR", "system": "5gcore", "component": "SMF", "message": "N4 Session Establishment Failed - Cause: 54"}',
        'time="2026-03-17 05:15:00" level=warn service=UPF msg="GTP-U buffer usage high threshold exceeded"',
        "Mar 17 05:16:00 node-01 amf[4512]: [ERROR] NGAP Timeout waiting for gNodeB response",
        # Unparsed crash signature (should be classified & kept)
        "Segmentation fault in ../src/upf/gtp-path.c:512 core dumped",
        # Unparsed binary corruption (should be classified & kept)
        "corrupted_frame_" + "".join(chr(200 + i) for i in range(15)),
    ]

    result = plugin.analyze_lines(sample_lines, max_lines=50)
    assert result["total_scanned"] == len(sample_lines)
    assert result["crash_detected"] is True
    assert "../src/upf/gtp-path.c:412" in result["crash_locations"]
    assert "../src/upf/gtp-path.c:512" in result["crash_locations"]
    assert result["summary_metrics"]["info_count"] == 3
    assert result["summary_metrics"]["error_count"] >= 3
    assert result["summary_metrics"]["warn_count"] == 1
    assert result["summary_metrics"]["failure_breakdown"]["CRASH_SIGNATURE"] == 1
    assert result["summary_metrics"]["failure_breakdown"]["BINARY_DATA"] == 1
    # Only the 6 high-signal lines should pass (3 noisy INFO lines filtered out)
    assert result["filtered_total"] == 6
    assert result["returned_count"] == 6

    # Verify max_lines cap works strictly
    capped = plugin.analyze_lines(sample_lines, max_lines=2)
    assert capped["returned_count"] == 2
    assert capped["filtered_total"] == 6


def test_logs_plugin_real_file_and_service():
    plugin = LogsPlugin()

    # 1. Real upf1.log file
    res_upf1 = plugin.fetch_file_logs(file_path="app/upf1.log", tail=350, max_lines=20)
    assert res_upf1["status"] == "ok"
    assert res_upf1["data"]["total_scanned"] > 0
    assert res_upf1["data"]["summary_metrics"]["error_count"] > 0
    assert res_upf1["data"]["returned_count"] <= 20

    # 2. Real 5.5 GB upf.log file
    res_upf = plugin.fetch_file_logs(file_path="app/upf.log", tail=200, max_lines=10)
    assert res_upf["status"] == "ok"
    assert res_upf["data"]["file_size_bytes"] > 0

    # 3. Runtime service logs (mock or live Docker/K8s)
    res_svc = plugin.fetch_service_logs("niralos-upf-01", tail=200, max_lines=10)
    assert res_svc["status"] == "ok"
    assert res_svc["data"]["source"] == "runtime:niralos-upf-01"

    # 4. Missing file error handling
    res_missing = plugin.fetch_file_logs(file_path="app/does_not_exist.log")
    assert res_missing["status"] == "error"
