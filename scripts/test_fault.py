# scripts/test_fault.py
"""
Hackathon Live Demo Fault Injector Script.

Usage:
  1. Against running FastAPI server (default):
       python scripts/test_fault.py --server http://127.0.0.1:8000 --scenario upf_packet_drop
  2. Standalone local mode (no server needed — runs Watcher -> AI Brain -> Remediation in terminal):
       python scripts/test_fault.py --local --scenario upf_packet_drop
       python scripts/test_fault.py --local --scenario pfcp_drop
       python scripts/test_fault.py --local --scenario upf_crash
"""

import argparse
import json
import sys
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def run_local_demo(scenario: str, packet_drop: float, upf_latency: float) -> None:
    from brain.agent import TelecomAIOpsBrain
    from watcher.anomaly_watcher import AnomalyWatcher

    print(f"\n[DEMO] Running standalone silent-degradation scenario: '{scenario}'")
    watcher = AnomalyWatcher()
    brain = TelecomAIOpsBrain()

    print("[1/4] Warming up AnomalyWatcher with 10 healthy baseline ticks...")
    for i in range(10):
        watcher.inject_synthetic_snapshot({
            "packet_drop_pct": 0.02 + i * 0.002,
            "upf_latency_ms": 1.8 + i * 0.04,
        })

    print(f"[2/4] Injecting silent fault '{scenario}' (pods remain Green/Running)...")
    if scenario == "pfcp_drop":
        overrides = {"all_pods_running": True, "pfcp_associated": False}
    elif scenario == "upf_crash":
        overrides = {"all_pods_running": True, "crash_detected": 1, "crash_signatures": 6, "error_rate": 0.4}
    else:
        overrides = {"all_pods_running": True, "packet_drop_pct": packet_drop, "upf_latency_ms": upf_latency}

    alert = watcher.inject_synthetic_snapshot(overrides)
    print(f"      -> Watcher Verdict: {alert['alert_type']} | risk={alert['risk_level']} | anomaly={alert['anomaly_score']}")

    print("[3/4] Waking up LangGraph AI Brain (4-step investigation)...")
    res = brain.investigate(
        alert=alert,
        include_live_network=False,
        on_step=lambda ev: print(f"      -> [{ev['step'].upper()}] {ev['summary']}"),
    )

    print("\n[4/4] FINAL DIAGNOSIS & RECOMMENDED FIX:")
    print(json.dumps(res["diagnosis"], indent=2))


def run_server_demo(server_url: str, scenario: str, packet_drop: float, upf_latency: float) -> None:
    url = f"{server_url.rstrip('/')}/api/fault/inject"
    print(f"\n[DEMO] Triggering fault '{scenario}' via {url} ...")
    with httpx.Client(timeout=60.0) as client:
        resp = client.post(
            url,
            json={
                "scenario": scenario,
                "packet_drop_pct": packet_drop,
                "upf_latency_ms": upf_latency,
                "trigger_brain": True,
                "include_live_network": False,
            },
        )
        resp.raise_for_status()
        data = resp.json()

    print("\n=== WATCHER ALERT ===")
    alert = data.get("watcher_alert") or {}
    print(f"  Alert Type : {alert.get('alert_type')}")
    print(f"  Risk Level : {alert.get('risk_level')} (anomaly={alert.get('anomaly_score')})")
    print(f"  Reasons    : {alert.get('reasons')}")

    inv = data.get("investigation") or {}
    print("\n=== AI BRAIN DIAGNOSIS ===")
    print(json.dumps(inv.get("diagnosis"), indent=2))

    ticket = inv.get("action_ticket") or {}
    if ticket:
        print("\n=== APPROVE FIX COMMAND ===")
        print(
            f"  POST {server_url.rstrip('/')}/api/action/approve "
            f"body={json.dumps({'action': ticket['action'], 'target': ticket['target'], 'action_id': ticket['action_id']})}"
        )


def main():
    parser = argparse.ArgumentParser(description="NIRAL 5G AIOps Hackathon Fault Injector")
    parser.add_argument("--local", action="store_true", help="Run standalone without FastAPI server")
    parser.add_argument("--server", default="http://127.0.0.1:8000", help="FastAPI server base URL")
    parser.add_argument("--scenario", default="upf_packet_drop", choices=["upf_packet_drop", "pfcp_drop", "upf_crash"])
    parser.add_argument("--packet-drop", type=float, default=20.0)
    parser.add_argument("--upf-latency", type=float, default=64.5)
    args = parser.parse_args()

    if args.local:
        run_local_demo(args.scenario, args.packet_drop, args.upf_latency)
    else:
        run_server_demo(args.server, args.scenario, args.packet_drop, args.upf_latency)


if __name__ == "__main__":
    main()
