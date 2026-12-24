# tests/test_phase5.py
"""Verification suite for Phase 5 (Proactive Anomaly Watcher & Silent Degradation Detection)."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from watcher.anomaly_watcher import AnomalyWatcher


def test_watcher_learns_healthy_baseline_without_alerts():
    watcher = AnomalyWatcher()
    for i in range(12):
        res = watcher.inject_synthetic_snapshot({
            "packet_drop_pct": 0.02 + (i * 0.002),
            "upf_latency_ms": 1.8 + (i * 0.05),
            "amf_latency_ms": 12.0 + i * 0.2,
            "error_rate": 0.0,
        })
        assert res["alert_triggered"] is False
        assert res["risk_level"] == "NORMAL"

    assert watcher.detector.is_trained is True
    assert len(watcher.healthy_history) == 12


def test_watcher_detects_silent_degradation_and_prevents_poisoning():
    alerts_received = []
    watcher = AnomalyWatcher(on_alert=lambda ev: alerts_received.append(ev))

    # Build healthy baseline
    for i in range(10):
        watcher.inject_synthetic_snapshot({"packet_drop_pct": 0.01, "upf_latency_ms": 2.0})
    baseline_len = len(watcher.healthy_history)
    assert baseline_len == 10

    # Inject silent degradation: pods still Running, but 20% packet loss & 65ms latency
    fault = watcher.inject_synthetic_snapshot({
        "all_pods_running": True,
        "packet_drop_pct": 20.0,
        "upf_latency_ms": 65.0,
    })
    assert fault["alert_triggered"] is True
    assert fault["alert_type"] == "SILENT_DEGRADATION_DETECTED"
    assert fault["risk_level"] == "CRITICAL"
    assert fault["suspected_component"] == "niralos-upf-01"
    assert fault["anomaly_score"] >= 0.90
    assert len(alerts_received) == 1

    # Anti-poisoning check: faulty snapshot MUST NOT enter healthy_history
    assert len(watcher.healthy_history) == baseline_len


def test_watcher_detects_pfcp_association_drop():
    watcher = AnomalyWatcher()
    fault = watcher.inject_synthetic_snapshot({
        "all_pods_running": True,
        "pfcp_associated": False,
    })
    assert fault["alert_triggered"] is True
    assert fault["alert_type"] == "SILENT_DEGRADATION_DETECTED"
    assert fault["suspected_component"] == "niralos-smf-01"
    assert any("PFCP" in r for r in fault["reasons"])


def test_watcher_offline_snapshot_collection():
    watcher = AnomalyWatcher()
    snap = watcher.collect_snapshot(include_live_network=False)
    assert "runtime" in snap["sources_ok"]
    assert "logs" in snap["sources_ok"]
    assert snap["services_total"] >= 1
