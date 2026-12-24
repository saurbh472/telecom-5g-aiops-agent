# tests/test_phase3.py
"""Unit & contract tests for Phase 3 (DBStatsPlugin & APIStatsPlugin)."""

import sys
from pathlib import Path
import httpx
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from plugins.api_plugin import APIStatsPlugin, _compact_payload
from plugins.base import BasePlugin
from plugins.db_plugin import DBStatsPlugin, _assert_read_only_sql


def test_read_only_sql_guard():
    _assert_read_only_sql("SELECT * FROM nf_status LIMIT 5;")
    _assert_read_only_sql("WITH cte AS (SELECT 1) SELECT * FROM cte;")

    for bad_sql in (
        "DELETE FROM nf_status;",
        "DROP TABLE nf_status;",
        "UPDATE nf_status SET nf_status='DOWN';",
        "INSERT INTO nf_status VALUES (1);",
        "SELECT 1; DROP TABLE users;",
    ):
        with pytest.raises(ValueError):
            _assert_read_only_sql(bad_sql)


def test_db_plugin_metadata_and_unknown_metric():
    plugin = DBStatsPlugin()
    assert isinstance(plugin, BasePlugin)

    metrics = plugin.list_metrics()
    assert "n3_n4_n6_interface_health" in metrics
    assert "nf_status_overview" in metrics
    assert "subscriber_summary" in metrics

    err = plugin.run_db_metric("nonexistent_metric")
    assert err["status"] == "error"


def test_api_plugin_metadata_and_validation():
    plugin = APIStatsPlugin()
    assert isinstance(plugin, BasePlugin)

    endpoints = plugin.list_endpoints()
    assert "smf_pfcp_status" in endpoints
    assert "amf_gnb_ue_total_count" in endpoints
    assert "upf_if_combine_stat" in endpoints

    smf_only = plugin.list_endpoints(group="smf")
    assert all(v["group"] == "smf" for v in smf_only.values())
    assert len(smf_only) == 6

    # Unknown endpoint
    err = plugin.fetch_api_stats("does_not_exist")
    assert err["status"] == "error"

    # Missing required path param
    missing_param = plugin.fetch_api_stats("amf_ue_statfile_buffer")
    assert missing_param["status"] == "error"
    assert "filename" in missing_param["error"]


def test_api_plugin_handles_timeout_gracefully(monkeypatch):
    def _raise_timeout(*args, **kwargs):
        raise httpx.ReadTimeout("Simulated timeout")

    monkeypatch.setattr(httpx.Client, "request", _raise_timeout)
    plugin = APIStatsPlugin()
    resp = plugin.fetch_api_stats("smf_pfcp_status")
    assert resp["status"] == "timeout"
    assert "timed out" in resp["error"].lower()


def test_compact_payload():
    big_list = list(range(100))
    compacted = _compact_payload(big_list, max_items=10)
    assert compacted["total_items"] == 100
    assert len(compacted["items"]) == 10

    big_text = "x" * 5000
    assert len(_compact_payload(big_text, max_text_chars=500)) == 500
