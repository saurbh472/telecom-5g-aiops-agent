# tests/test_phase6.py
"""Verification suite for Phase 6 (LangGraph 4-Step AI Brain + Hermes Integration)."""

import json
import sys
from pathlib import Path
import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from brain.agent import TelecomAIOpsBrain, _extract_json_block


def test_extract_json_block():
    raw = 'Here is the analysis:\n```json\n{"root_cause": "GTP-U drop", "confidence": 0.95}\n```'
    parsed = _extract_json_block(raw)
    assert parsed["root_cause"] == "GTP-U drop"
    assert parsed["confidence"] == 0.95


def test_brain_4_step_silent_upf_packet_drop():
    brain = TelecomAIOpsBrain(llm_cfg={"active_provider": "rule"})
    streamed_steps = []

    alert = {
        "alert_type": "SILENT_DEGRADATION_DETECTED",
        "risk_level": "CRITICAL",
        "anomaly_score": 0.98,
        "suspected_component": "niralos-upf-01",
        "reasons": ["UPF GTP-U packet drop spike (20.0%)", "High UPF data-plane latency (64.5 ms)"],
        "snapshot": {"all_pods_running": True, "packet_drop_pct": 20.0, "upf_latency_ms": 64.5},
    }

    res = brain.investigate(
        alert=alert,
        include_live_network=False,
        on_step=lambda ev: streamed_steps.append(ev["step"]),
    )

    assert streamed_steps == ["triage", "investigate", "rag_lookup", "diagnose"]
    diag = res["diagnosis"]
    assert diag["severity"] == "CRITICAL"
    assert diag["suspected_component"] == "niralos-upf-01"
    assert diag["confidence"] >= 0.85
    assert diag["recommended_action"]["action"] in ("sdn_reroute", "restart_service")
    assert diag["recommended_action"]["requires_approval"] is True
    assert len(res["rag_references"]) >= 1


def test_brain_pfcp_association_drop():
    brain = TelecomAIOpsBrain(llm_cfg={"active_provider": "rule"})
    alert = {
        "alert_type": "SILENT_DEGRADATION_DETECTED",
        "risk_level": "CRITICAL",
        "anomaly_score": 0.90,
        "suspected_component": "niralos-smf-01",
        "reasons": ["SMF-to-UPF PFCP N4 association lost"],
        "snapshot": {"all_pods_running": True, "pfcp_associated": False},
    }
    res = brain.investigate(alert=alert, include_live_network=False)
    diag = res["diagnosis"]
    assert "PFCP" in diag["root_cause"]
    assert diag["recommended_action"]["action"] == "restart_service"


def test_brain_operator_natural_language_query():
    brain = TelecomAIOpsBrain(llm_cfg={"active_provider": "rule"})
    res = brain.investigate(
        user_query="AMF critical alarm_id 37 gNodeB disconnect on 192.168.0.156",
        include_live_network=False,
    )
    assert res["triage"]["suspected_component"] == "niralos-amf-01"
    assert len(res["steps"]) == 4
    assert res["diagnosis"]["root_cause"]


def test_brain_hermes_live_json_parsing(monkeypatch):
    mock_llm_json = {
        "root_cause": "GTP-U N3 ring buffer overflow on niralos-upf-01",
        "confidence": 0.96,
        "severity": "CRITICAL",
        "suspected_component": "niralos-upf-01",
        "rag_reference": "troubleshooting_runbooks.md -> Runbook 1",
        "suggested_fix": "Reroute GTP-U traffic via SDN and restart niralos-upf-01",
        "recommended_action": {"action": "sdn_reroute", "target": "niralos-upf-01", "requires_approval": True},
        "evidence_summary": ["20% packet drop on N3", "Pod still Running"],
    }

    class _FakeResp:
        status_code = 200
        def json(self):
            return {"choices": [{"message": {"content": json.dumps(mock_llm_json)}}]}

    monkeypatch.setattr(httpx.Client, "post", lambda *a, **kw: _FakeResp())

    brain = TelecomAIOpsBrain(llm_cfg={
        "base_url": "http://192.168.2.3:8642/v1",
        "api_key": "test-bearer-key",
        "model": "hermes-agent",
        "timeout_seconds": 10,
    })
    res = brain.investigate(
        alert={"suspected_component": "niralos-upf-01", "reasons": ["UPF packet drop 20%"]},
        include_live_network=False,
    )
    assert res["diagnosis"]["llm_mode"] == "hermes_live"
    assert res["diagnosis"]["root_cause"] == mock_llm_json["root_cause"]
    assert res["diagnosis"]["confidence"] == 0.96
