# tests/test_phase1.py
"""Thorough verification suite for Phase 1 (Config Loader, BasePlugin, NetSecStub, RuntimeDriver)."""

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.loader import ConfigLoader, load_config
from plugins.base import BasePlugin
from plugins.netsec_stub import NetSecStubPlugin
from plugins.runtime_driver import (
    RuntimeDriver,
    _parse_k8s_cpu_to_pct,
    _parse_k8s_mem_to_mb,
)


def test_config_loader_all_files():
    loader = ConfigLoader()
    all_cfg = loader.load_all()
    assert set(all_cfg.keys()) == {"config", "queries", "apis", "topology"}

    dbs = all_cfg["config"]["databases"]
    assert dbs["mysql_analytics"]["host"] == "192.168.2.7"
    assert dbs["mysql_analytics"]["database"] == "network_ai"
    assert dbs["mysql_backend"]["database"] == "backend_db"
    assert dbs["timescaledb"]["host"] == "192.168.2.7"
    assert dbs["timescaledb"]["database"] == "timescale_db"
    assert dbs["mongodb"]["database"] == "niralos"


def test_config_env_override(monkeypatch):
    monkeypatch.setenv("RUNTIME_MODE", "mock")
    cfg = load_config("config.yaml")
    assert cfg["runtime"]["mode"] == "mock"


def test_netsec_stub_plugin():
    plugin = NetSecStubPlugin()
    assert isinstance(plugin, BasePlugin)

    hc = plugin.health_check()
    assert hc["healthy"] is True
    assert hc["mode"] == "stub"

    ok_resp = plugin.run(tool="suricata_alerts", target="niralos-upf-01")
    assert ok_resp["status"] == "not_implemented"
    assert ok_resp["data"]["tool"] == "suricata_alerts"

    err_resp = plugin.run(tool="invalid_tool")
    assert err_resp["status"] == "error"


def test_runtime_driver_operations():
    driver = RuntimeDriver()
    assert isinstance(driver, BasePlugin)

    hc = driver.health_check()
    assert hc["healthy"] is True
    assert hc["mode"] in ("k8s", "docker", "mock")

    svcs = driver.list_services(filter_5g=True)
    assert svcs["status"] == "ok"
    assert isinstance(svcs["data"]["services"], list)

    if svcs["data"]["services"]:
        first_name = svcs["data"]["services"][0]["name"]
        stats = driver.get_resource_stats(first_name)
        assert stats["status"] == "ok"
        assert "cpu_pct" in stats["data"]
        assert "memory_mb" in stats["data"]

        logs = driver.get_service_logs(first_name, tail=20)
        assert logs["status"] == "ok"
        assert isinstance(logs["data"]["lines"], list)

    # Test dispatcher & error path
    via_run = driver.run(action="list_services", filter_5g=True)
    assert via_run["status"] == "ok"

    bad_action = driver.run(action="nonexistent")
    assert bad_action["status"] == "error"


def test_k8s_unit_parsers():
    assert _parse_k8s_cpu_to_pct("250m") == 25.0
    assert _parse_k8s_cpu_to_pct("500000000n") == 50.0
    assert _parse_k8s_cpu_to_pct("1") == 100.0
    assert _parse_k8s_mem_to_mb("256Mi") == 256.0
    assert _parse_k8s_mem_to_mb("1Gi") == 1024.0
    assert _parse_k8s_mem_to_mb("1024Ki") == 1.0
