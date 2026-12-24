# watcher/anomaly_watcher.py
"""
Component 6 — Proactive Anomaly Watcher (30-second Multi-Source Loop).

Monitors live 5G Core telemetry across all 4 plugins:
  1. RuntimeDriver  (container/pod health, CPU %, Memory MB)
  2. LogsPlugin     (error_rate, parse_error_rate, crash_detected, binary_failures)
  3. DBStatsPlugin  (TimescaleDB N3/N4/N6 packet drop %, UPF latency, MySQL alarms)
  4. APIStatsPlugin (SMF PFCP association status, AMF latency)

Reuses your existing RiskEngine (app/risk/risk_engine.py) and scikit-learn IsolationForest
(with a deterministic pure-Python statistical z-score fallback if native scipy DLLs are
unavailable in a restricted environment) plus a poison-proof sliding healthy history.

Specifically detects **Silent Degradation**: when Kubernetes/Docker still reports pods as
Green (`Running`), yet 5G data-plane or control-plane KPIs degrade abnormally.
"""

import math
import sys
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.risk.risk_engine import RiskEngine
from config.loader import load_config
from plugins.api_plugin import APIStatsPlugin
from plugins.db_plugin import DBStatsPlugin
from plugins.logs_plugin import LogsPlugin
from plugins.runtime_driver import RuntimeDriver


FEATURE_KEYS = (
    "packet_drop_pct",
    "upf_latency_ms",
    "amf_latency_ms",
    "error_rate",
    "parse_error_rate",
    "cpu_pct_max",
    "critical_alarms",
    "crash_detected",
)


class _MultiMetricDetector:
    """
    Wraps scikit-learn IsolationForest over the 8 multi-source 5G KPIs, with an automatic
    pure-Python z-score fallback if sklearn/scipy native DLLs cannot load in sandbox.
    """

    def __init__(self, contamination: float = 0.05):
        self.contamination = contamination
        self.backend = "zscore_fallback"
        self._model = None
        self.is_trained = False
        self._history_vectors: List[List[float]] = []

        try:
            from sklearn.ensemble import IsolationForest  # type: ignore

            self._model = IsolationForest(
                n_estimators=100,
                contamination=contamination,
                random_state=42,
            )
            self.backend = "isolation_forest"
        except Exception:
            self._model = None
            self.backend = "zscore_fallback"

    def _to_vector(self, snapshot: Dict[str, Any]) -> List[float]:
        return [float(snapshot.get(k, 0.0) or 0.0) for k in FEATURE_KEYS]

    def train(self, healthy_snapshots: List[Dict[str, Any]]) -> None:
        if len(healthy_snapshots) < 5:
            return
        vectors = [self._to_vector(s) for s in healthy_snapshots]
        self._history_vectors = vectors
        if self.backend == "isolation_forest" and self._model is not None:
            try:
                import numpy as np

                self._model.fit(np.array(vectors))
                self.is_trained = True
                return
            except Exception:
                self.backend = "zscore_fallback"
        self.is_trained = True

    def score(self, snapshot: Dict[str, Any]) -> float:
        vec = self._to_vector(snapshot)

        # Base ML / statistical score in [0.0, 1.0]
        score = 0.0
        if self.is_trained:
            if self.backend == "isolation_forest" and self._model is not None:
                try:
                    import numpy as np

                    raw = float(self._model.decision_function(np.array([vec]))[0])
                    score = max(0.0, min(1.0, round(0.5 - (raw * 2.0), 4)))
                except Exception:
                    score = self._zscore_anomaly(vec)
            else:
                score = self._zscore_anomaly(vec)

        # Telecom domain hard floors so severe silent degradations are never missed
        if float(snapshot.get("crash_detected", 0)) >= 1:
            score = max(score, 0.95)
        if float(snapshot.get("packet_drop_pct", 0.0)) >= 5.0:
            score = max(score, 0.90)
        elif float(snapshot.get("packet_drop_pct", 0.0)) >= 1.0:
            score = max(score, 0.72)
        if float(snapshot.get("upf_latency_ms", 0.0)) >= 50.0:
            score = max(score, 0.85)
        elif float(snapshot.get("upf_latency_ms", 0.0)) >= 20.0:
            score = max(score, 0.65)
        if snapshot.get("pfcp_associated") is False:
            score = max(score, 0.88)
        if float(snapshot.get("error_rate", 0.0)) >= 0.25:
            score = max(score, 0.82)

        return round(min(1.0, max(0.0, score)), 4)

    def _zscore_anomaly(self, vec: List[float]) -> float:
        if len(self._history_vectors) < 5:
            return 0.0
        n = len(self._history_vectors)
        max_z = 0.0
        for idx in range(len(vec)):
            col = [row[idx] for row in self._history_vectors]
            mean = sum(col) / n
            var = sum((x - mean) ** 2 for x in col) / max(n - 1, 1)
            std = math.sqrt(var)
            diff = abs(vec[idx] - mean)
            if std > 1e-6:
                z = diff / std
            elif diff > 1e-3:
                z = min(10.0, diff * 5.0)
            else:
                z = 0.0
            if z > max_z:
                max_z = z
        # Map z-score smoothly to [0, 1] (z >= 3.5 -> ~0.78+)
        return round(min(1.0, max(0.0, 1.0 - math.exp(-max_z / 2.5))), 4)


class AnomalyWatcher:
    """Proactive 30-second multi-source watcher for silent 5G Core degradation."""

    def __init__(
        self,
        runtime_driver: Optional[RuntimeDriver] = None,
        logs_plugin: Optional[LogsPlugin] = None,
        db_plugin: Optional[DBStatsPlugin] = None,
        api_plugin: Optional[APIStatsPlugin] = None,
        on_alert: Optional[Callable[[Dict[str, Any]], None]] = None,
        watcher_cfg: Optional[Dict[str, Any]] = None,
    ):
        cfg = watcher_cfg if watcher_cfg is not None else load_config("config.yaml").get("watcher", {})
        self.interval_seconds = int(cfg.get("interval_seconds", 30))
        self.min_training_samples = int(cfg.get("min_training_samples", 10))
        self.contamination = float(cfg.get("contamination", 0.05))
        self.auto_trigger_brain = bool(cfg.get("auto_trigger_brain", True))

        self.runtime_driver = runtime_driver if runtime_driver is not None else RuntimeDriver()
        self.logs_plugin = logs_plugin if logs_plugin is not None else LogsPlugin(runtime_driver=self.runtime_driver)
        self.db_plugin = db_plugin if db_plugin is not None else DBStatsPlugin()
        self.api_plugin = api_plugin if api_plugin is not None else APIStatsPlugin()

        self.risk_engine = RiskEngine()
        self.detector = _MultiMetricDetector(contamination=self.contamination)
        self.healthy_history: Deque[Dict[str, Any]] = deque(maxlen=200)
        self.alert_history: Deque[Dict[str, Any]] = deque(maxlen=50)
        self.latest_evaluation: Optional[Dict[str, Any]] = None

        self.on_alert = on_alert
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # =========================================================================
    # TELEMETRY SNAPSHOT COLLECTION
    # =========================================================================

    def collect_snapshot(self, include_live_network: bool = True) -> Dict[str, Any]:
        """Gather a compact, normalized multi-source KPI snapshot across all 4 plugins."""
        snapshot: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "all_pods_running": True,
            "services_total": 0,
            "services_running": 0,
            "cpu_pct_max": 0.0,
            "memory_mb_max": 0.0,
            "packet_drop_pct": 0.0,
            "upf_latency_ms": 0.0,
            "amf_latency_ms": 0.0,
            "pfcp_associated": True,
            "critical_alarms": 0,
            "error_rate": 0.0,
            "parse_error_rate": 0.0,
            "crash_signatures": 0,
            "binary_failures": 0,
            "truncated_logs": 0,
            "unknown_formats": 0,
            "crash_detected": 0,
            "sources_ok": [],
        }

        # 1. Runtime stats (fast listing without per-container stats overhead)
        rt = self.runtime_driver.list_services(filter_5g=True, include_stats=False)
        if rt.get("status") == "ok":
            svcs = (rt.get("data") or {}).get("services") or []
            snapshot["services_total"] = len(svcs)
            running = [s for s in svcs if str(s.get("status", "")).lower() == "running"]
            snapshot["services_running"] = len(running)
            snapshot["all_pods_running"] = len(svcs) > 0 and len(running) == len(svcs)
            if svcs:
                snapshot["cpu_pct_max"] = round(max(float(s.get("cpu_pct", 0.0)) for s in svcs), 2)
                snapshot["memory_mb_max"] = round(max(float(s.get("memory_mb", 0.0)) for s in svcs), 2)
            snapshot["sources_ok"].append("runtime")

        # 2. Logs telemetry (prefer LIVE container logs from niralos-upf-1, fallback to file)
        lg = self.logs_plugin.fetch_service_logs("niralos-upf-1", tail=120, max_lines=10)
        if lg.get("status") != "ok":
            lg = self.logs_plugin.fetch_file_logs(tail=200, max_lines=10)
        if lg.get("status") == "ok":
            sm = (lg.get("data") or {}).get("summary_metrics") or {}
            fb = sm.get("failure_breakdown") or {}
            snapshot["error_rate"] = float(sm.get("error_rate", 0.0))
            snapshot["parse_error_rate"] = float(sm.get("parse_error_rate", 0.0))
            snapshot["crash_signatures"] = int(fb.get("CRASH_SIGNATURE", 0))
            snapshot["binary_failures"] = int(fb.get("BINARY_DATA", 0))
            snapshot["truncated_logs"] = int(fb.get("TRUNCATED_LOG", 0))
            snapshot["unknown_formats"] = int(fb.get("UNKNOWN_FORMAT", 0))
            snapshot["crash_detected"] = 1 if (lg.get("data") or {}).get("crash_detected") else 0
            snapshot["sources_ok"].append("logs")

        if include_live_network:
            # 3. Database telemetry (TimescaleDB + MySQL backend_db)
            if_health = self.db_plugin.run_db_metric("n3_n4_n6_interface_health", max_rows=10)
            if if_health.get("status") == "ok":
                rows = (if_health.get("data") or {}).get("rows") or []
                drops = [float(r["drop_rate_pct"]) for r in rows if r.get("drop_rate_pct") is not None]
                if drops:
                    snapshot["packet_drop_pct"] = round(max(drops), 4)
                snapshot["sources_ok"].append("timescaledb")

            upf_lat = self.db_plugin.run_db_metric("upf_latency_health", max_rows=10)
            if upf_lat.get("status") == "ok":
                rows = (upf_lat.get("data") or {}).get("rows") or []
                lats = [float(r["avg_latency_ms"]) for r in rows if r.get("avg_latency_ms") is not None]
                if lats:
                    snapshot["upf_latency_ms"] = round(max(lats), 4)

            alarms = self.db_plugin.run_db_metric("recent_alarms", max_rows=20)
            if alarms.get("status") == "ok":
                rows = (alarms.get("data") or {}).get("rows") or []
                snapshot["critical_alarms"] = sum(
                    1 for r in rows if str(r.get("alarm_level", "")).lower() == "critical"
                )
                snapshot["sources_ok"].append("mysql_backend")

            # 4. REST API telemetry (SMF PFCP status + AMF latency)
            pfcp = self.api_plugin.fetch_api_stats("smf_pfcp_status")
            if pfcp.get("status") == "ok":
                payload = (pfcp.get("data") or {}).get("payload") or {}
                pfcp_list = payload.get("pfcpStatus") if isinstance(payload, dict) else None
                if isinstance(pfcp_list, list) and pfcp_list:
                    snapshot["pfcp_associated"] = all(
                        item.get("nfStatus") == "PFCP_Associated" for item in pfcp_list
                    )
                snapshot["sources_ok"].append("smf_api")

            amf_lat = self.api_plugin.fetch_api_stats("amf_latency")
            if amf_lat.get("status") == "ok":
                payload = (amf_lat.get("data") or {}).get("payload") or {}
                if isinstance(payload, dict):
                    reg = payload.get("Registration") or {}
                    snapshot["amf_latency_ms"] = float(reg.get("Average_Registration_latency", 0.0) or 0.0)
                snapshot["sources_ok"].append("amf_api")

        return snapshot

    # =========================================================================
    # EVALUATION & SILENT DEGRADATION DETECTION
    # =========================================================================

    def evaluate_snapshot(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        """Score a telemetry snapshot, detect silent degradation, and update healthy history."""
        # Train model once enough healthy samples have accumulated (and retrain periodically)
        if len(self.healthy_history) >= self.min_training_samples:
            if not self.detector.is_trained or len(self.healthy_history) % 10 == 0:
                self.detector.train(list(self.healthy_history))

        anomaly_score = self.detector.score(snapshot)

        # Reuse existing RiskEngine trend evaluation
        risk_score, risk_level = self.risk_engine.evaluate_with_history(
            features=snapshot,
            anomaly_score=anomaly_score,
            historical_features=list(self.healthy_history),
        )

        reasons, suspected_component = self._identify_reasons(snapshot, anomaly_score)

        # Escalate risk_level when ML/telecom anomaly score crosses severe thresholds
        if anomaly_score >= 0.85:
            risk_level = "CRITICAL"
        elif anomaly_score >= 0.70 and risk_level == "NORMAL":
            risk_level = "WARNING"

        is_anomalous = risk_level in ("WARNING", "CRITICAL") or len(reasons) > 0
        is_silent_degradation = is_anomalous and bool(snapshot.get("all_pods_running", True))

        # Anti-poisoning: only store clean NORMAL snapshots in the baseline history
        if not is_anomalous:
            self.healthy_history.append(snapshot)

        alert_type = None
        if is_silent_degradation:
            alert_type = "SILENT_DEGRADATION_DETECTED"
        elif is_anomalous:
            alert_type = "CRITICAL_ANOMALY_DETECTED"

        evaluation: Dict[str, Any] = {
            "timestamp": snapshot.get("timestamp", datetime.now(timezone.utc).isoformat()),
            "detector_backend": self.detector.backend,
            "is_trained": self.detector.is_trained,
            "healthy_samples": len(self.healthy_history),
            "anomaly_score": anomaly_score,
            "risk_score": round(float(risk_score), 2),
            "risk_level": risk_level,
            "all_pods_running": bool(snapshot.get("all_pods_running", True)),
            "alert_triggered": alert_type is not None,
            "alert_type": alert_type,
            "suspected_component": suspected_component,
            "reasons": reasons,
            "snapshot": snapshot,
        }

        self.latest_evaluation = evaluation

        if alert_type:
            self.alert_history.append(evaluation)
            print(
                f"ALERT: {alert_type} | component={suspected_component} | "
                f"risk={risk_level} (score={risk_score:.1f}) | anomaly={anomaly_score} | reasons={reasons}"
            )
            if self.on_alert:
                try:
                    self.on_alert(evaluation)
                except Exception as e:
                    print(f"⚠️ on_alert callback failed: {e}")

        return evaluation

    def _identify_reasons(self, s: Dict[str, Any], anomaly_score: float) -> Tuple[List[str], str]:
        reasons: List[str] = []
        suspected = "niralos-upf-01"

        if float(s.get("packet_drop_pct", 0.0)) >= 1.0:
            reasons.append(f"UPF GTP-U packet drop spike ({s['packet_drop_pct']}%)")
            suspected = "niralos-upf-01"
        if float(s.get("upf_latency_ms", 0.0)) >= 20.0:
            reasons.append(f"High UPF data-plane latency ({s['upf_latency_ms']} ms)")
            suspected = "niralos-upf-01"
        if s.get("pfcp_associated") is False:
            reasons.append("SMF-to-UPF PFCP N4 association lost")
            suspected = "niralos-smf-01"
        if float(s.get("amf_latency_ms", 0.0)) >= 500.0:
            reasons.append(f"High AMF registration latency ({s['amf_latency_ms']} ms)")
            suspected = "niralos-amf-01"
        if float(s.get("crash_detected", 0)) >= 1:
            reasons.append("UPF crash signature / binary corruption detected in logs")
            suspected = "niralos-upf-01"
        if float(s.get("error_rate", 0.0)) >= 0.15:
            reasons.append(f"Elevated log error rate ({round(float(s['error_rate']) * 100, 1)}%)")
        if int(s.get("binary_failures", 0)) > 0 or float(s.get("parse_error_rate", 0.0)) >= 0.5:
            reasons.append(
                f"Log corruption/unparsed spike (binary={s.get('binary_failures', 0)}, "
                f"parse_error_rate={round(float(s.get('parse_error_rate', 0.0)) * 100, 1)}%)"
            )
        if anomaly_score >= 0.70 and not reasons:
            reasons.append(f"ML anomaly detector flagged unusual metric deviation (score={anomaly_score})")

        return reasons, suspected

    # =========================================================================
    # EXECUTION HELPERS (SINGLE TICK, FAULT INJECTION, BACKGROUND LOOP)
    # =========================================================================

    def run_once(self, include_live_network: bool = True) -> Dict[str, Any]:
        snapshot = self.collect_snapshot(include_live_network=include_live_network)
        return self.evaluate_snapshot(snapshot)

    def inject_synthetic_snapshot(self, overrides: Dict[str, Any]) -> Dict[str, Any]:
        """Inject a deterministic synthetic fault snapshot (used by tests & demo fault script)."""
        base = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "all_pods_running": True,
            "services_total": 4,
            "services_running": 4,
            "cpu_pct_max": 35.0,
            "memory_mb_max": 410.0,
            "packet_drop_pct": 0.05,
            "upf_latency_ms": 2.1,
            "amf_latency_ms": 15.0,
            "pfcp_associated": True,
            "critical_alarms": 0,
            "error_rate": 0.0,
            "parse_error_rate": 0.0,
            "crash_signatures": 0,
            "binary_failures": 0,
            "truncated_logs": 0,
            "unknown_formats": 0,
            "crash_detected": 0,
            "sources_ok": ["synthetic"],
        }
        base.update(overrides)
        return self.evaluate_snapshot(base)

    def start_background(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="anomaly-watcher")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.run_once(include_live_network=True)
            except Exception as e:
                print(f"⚠️ Watcher tick error: {e}")
            self._stop_event.wait(self.interval_seconds)


if __name__ == "__main__":
    import json

    watcher = AnomalyWatcher()
    print("=== LIVE WATCHER SNAPSHOT (192.168.2.7) ===")
    live_eval = watcher.run_once(include_live_network=True)
    print(json.dumps(live_eval, indent=2))

    print("\n=== SIMULATED SILENT DEGRADATION TEST (20% Packet Loss, Pods Running) ===")
    # Seed 10 healthy baseline ticks first
    for i in range(10):
        watcher.inject_synthetic_snapshot({"packet_drop_pct": 0.02 + i * 0.005, "upf_latency_ms": 1.8 + i * 0.05})
    fault_eval = watcher.inject_synthetic_snapshot({
        "all_pods_running": True,
        "packet_drop_pct": 20.0,
        "upf_latency_ms": 64.5,
    })
    print(json.dumps(fault_eval, indent=2))
