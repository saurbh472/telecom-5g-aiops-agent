# tests/test_phase7.py
"""End-to-end verification suite for Phase 7 (FastAPI Bridge, WebSocket Agent Stream, Action Approval)."""

import sys
from pathlib import Path
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from api.server import app


def test_root_and_plugins_registry():
    with TestClient(app) as client:
        ui = client.get("/")
        assert ui.status_code == 200
        assert "NIRAL 5G AI TELECOM" in ui.text
        assert "/static/app.js" in ui.text

        r = client.get("/api/info")
        assert r.status_code == 200
        assert "agent_stream" in r.json()["endpoints"]

        p = client.get("/api/plugins")
        assert p.status_code == 200
        names = {item["name"] for item in p.json()["plugins"]}
        assert {"runtime_driver", "logs_plugin", "db_plugin", "api_plugin", "netsec_plugin"}.issubset(names)


def test_status_endpoint():
    with TestClient(app) as client:
        r = client.get("/api/status?live_network=false")
        assert r.status_code == 200
        data = r.json()
        assert "runtime" in data
        assert "kpi_status" in data
        assert "rag" in data
        assert data["rag"]["indexed_chunks"] >= 10


def test_fault_inject_and_approve_action_flow():
    with TestClient(app) as client:
        # 1. Inject 20% packet loss silent degradation
        r = client.post("/api/fault/inject", json={
            "scenario": "upf_packet_drop",
            "packet_drop_pct": 20.0,
            "upf_latency_ms": 64.5,
            "trigger_brain": True,
            "include_live_network": False,
        })
        assert r.status_code == 200
        body = r.json()
        assert body["watcher_alert"]["alert_type"] == "SILENT_DEGRADATION_DETECTED"
        assert body["watcher_alert"]["risk_level"] == "CRITICAL"

        inv = body["investigation"]
        assert inv is not None
        assert len(inv["steps"]) == 4
        assert inv["diagnosis"]["severity"] == "CRITICAL"
        ticket = inv["action_ticket"]
        assert ticket["status"] == "pending_approval"

        # 2. Approve the recommended remediation action
        approve = client.post("/api/action/approve", json={
            "action": "restart_service",
            "target": "niralos-upf-01",
            "approved_by": "hackathon_judge",
            "action_id": ticket["action_id"],
        })
        assert approve.status_code == 200
        approve_body = approve.json()
        assert approve_body["status"] == "ok"
        assert approve_body["audit"]["approved_by"] == "hackathon_judge"
        assert approve_body["audit"]["execution_result"]["status"] == "ok"

        # 3. Verify invalid action rejected cleanly
        bad = client.post("/api/action/approve", json={
            "action": "rm_rf_everything",
            "target": "niralos-upf-01",
        })
        assert bad.status_code == 200
        assert bad.json()["status"] == "error"


def test_on_demand_investigate_endpoint():
    with TestClient(app) as client:
        r = client.post("/api/investigate", json={
            "query": "SMF PFCP N4 association failed Cause 54",
            "include_live_network": False,
        })
        assert r.status_code == 200
        data = r.json()
        assert data["triage"]["suspected_component"] == "niralos-smf-01"
        assert len(data["steps"]) == 4


def test_websocket_agent_stream_live_steps():
    with TestClient(app) as client:
        with client.websocket_connect("/ws/agent-stream") as ws:
            welcome = ws.receive_json()
            assert welcome["type"] == "connected"

            ws.send_json({"type": "ping"})
            pong = ws.receive_json()
            assert pong["type"] == "pong"

            ws.send_json({
                "type": "investigate",
                "query": "UPF GTP-U packet drop spike 20%",
                "include_live_network": False,
            })

            steps_seen = []
            for _ in range(5):
                msg = ws.receive_json()
                if msg["type"] == "agent_step":
                    steps_seen.append(msg["data"]["step"])
                elif msg["type"] == "investigation_complete":
                    assert msg["data"]["diagnosis"]["root_cause"]
                    break

            assert steps_seen == ["triage", "investigate", "rag_lookup", "diagnose"]
