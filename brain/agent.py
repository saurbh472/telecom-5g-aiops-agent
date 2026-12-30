# brain/agent.py
"""
Component 7 — The AI Brain (LangGraph 4-Step Workflow + Hermes / Nemotron 3 Super 120B).

Workflow Graph (enforced strictly via LangGraph StateGraph):
  1. triage      — Parses alert / user query, maps blast radius from config/topology_map.yaml.
  2. investigate — Calls the 4 plugins (RuntimeDriver, LogsPlugin, DBStatsPlugin, APIStatsPlugin).
  3. rag_lookup  — Queries ChromaDB / BM25 RAG store for matching 3GPP cause codes & NiralOS runbooks.
  4. diagnose    — Calls Hermes OpenAI-compatible endpoint (192.168.2.3:8642/v1) to synthesize
                   a structured root-cause diagnosis & safe remediation JSON (with deterministic
                   fallback if LLM_API_KEY is unset or Hermes is unreachable).

Emits real-time step events via `on_step(event_dict)` so FastAPI WS /ws/agent-stream
can stream every reasoning step live to the frontend.
"""

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TypedDict

import httpx
from langgraph.graph import END, StateGraph

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.loader import load_config
from plugins.api_plugin import APIStatsPlugin
from plugins.db_plugin import DBStatsPlugin
from plugins.logs_plugin import LogsPlugin
from plugins.runtime_driver import RuntimeDriver
from rag.rag_store import RAGStore


class InvestigationState(TypedDict, total=False):
    incident_id: str
    trigger_type: str
    alert: Dict[str, Any]
    user_query: str
    selected_node: str
    chat_history: List[Dict[str, str]]
    include_live_network: bool

    # Step 1 output
    triage: Dict[str, Any]
    # Step 2 output
    evidence: Dict[str, Any]
    # Step 3 output
    rag_matches: List[Dict[str, Any]]
    rag_query: str
    # Step 4 output
    diagnosis: Dict[str, Any]
    # Full execution trace for UI/WebSocket streaming
    steps_log: List[Dict[str, Any]]


def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    """Extract a JSON object from raw LLM output (handles ```json fenced blocks or plain JSON)."""
    if not text:
        return None
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        brace_start = cleaned.find("{")
        brace_end = cleaned.rfind("}")
        if brace_start != -1 and brace_end > brace_start:
            cleaned = cleaned[brace_start : brace_end + 1]
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


class TelecomAIOpsBrain:
    """LangGraph-orchestrated 5G Core AIOps Investigator backed by Hermes / Nemotron."""

    def __init__(
        self,
        runtime_driver: Optional[RuntimeDriver] = None,
        logs_plugin: Optional[LogsPlugin] = None,
        db_plugin: Optional[DBStatsPlugin] = None,
        api_plugin: Optional[APIStatsPlugin] = None,
        rag_store: Optional[RAGStore] = None,
        llm_cfg: Optional[Dict[str, Any]] = None,
    ):
        all_cfg = load_config("config.yaml")
        self.llm_cfg = dict(llm_cfg if llm_cfg is not None else all_cfg.get("llm", {}))
        self.active_provider: str = str(self.llm_cfg.get("active_provider", "auto")).lower()
        self.providers: Dict[str, Dict[str, Any]] = self._init_providers(self.llm_cfg)
        self.topology = load_config("topology_map.yaml").get("network_topology", {})

        self.runtime_driver = runtime_driver if runtime_driver is not None else RuntimeDriver()
        self.logs_plugin = logs_plugin if logs_plugin is not None else LogsPlugin(runtime_driver=self.runtime_driver)
        self.db_plugin = db_plugin if db_plugin is not None else DBStatsPlugin()
        self.api_plugin = api_plugin if api_plugin is not None else APIStatsPlugin()
        self.rag_store = rag_store if rag_store is not None else RAGStore()

        self._step_callback: Optional[Callable[[Dict[str, Any]], None]] = None
        self._graph = self._build_graph()

    def _init_providers(self, cfg: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        raw = cfg.get("providers")
        if isinstance(raw, dict) and raw:
            return {k: dict(v) for k, v in raw.items() if isinstance(v, dict)}
        # Backwards-compatible single-provider config (e.g. unit tests passing minimal llm_cfg)
        return {
            "hermes": {
                "label": "Primary LLM",
                "type": str(cfg.get("provider", "openai_compatible")),
                "base_url": str(cfg.get("base_url", "")),
                "api_key": str(cfg.get("api_key", "")),
                "model": str(cfg.get("model", "hermes-agent")),
                "timeout_seconds": float(cfg.get("timeout_seconds", 30)),
            }
        }

    def get_llm_config_view(self) -> Dict[str, Any]:
        """Return runtime LLM provider status with masked keys (safe for UI)."""
        def _mask(k: str) -> str:
            if not k or k in ("not-required", "ollama"):
                return ""
            return f"{k[:6]}…{k[-4:]}" if len(k) > 12 else "***"

        return {
            "active_provider": self.active_provider,
            "failover_order": ["nvidia", "gemini", "hermes", "rule"],
            "providers": {
                pid: {
                    "label": p.get("label", pid),
                    "type": p.get("type", "openai_compatible"),
                    "base_url": p.get("base_url", ""),
                    "model": p.get("model", ""),
                    "has_key": bool(p.get("api_key")) and p.get("api_key") not in ("not-required", "ollama"),
                    "key_masked": _mask(str(p.get("api_key", ""))),
                    "timeout_seconds": p.get("timeout_seconds", 25),
                }
                for pid, p in self.providers.items()
            },
        }

    def update_llm_config(
        self,
        active_provider: Optional[str] = None,
        provider_id: Optional[str] = None,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        provider_type: Optional[str] = None,
        label: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Hot-swap or add any new LLM provider, model, or API key at runtime without restarting."""
        if provider_id:
            pid = provider_id.strip().lower().replace(" ", "_")
            entry = self.providers.setdefault(
                pid,
                {
                    "label": (label or pid.upper()).strip(),
                    "type": (provider_type or "openai_compatible").strip().lower(),
                    "base_url": "",
                    "api_key": "",
                    "model": "",
                    "timeout_seconds": 25,
                },
            )
            if label is not None and label.strip():
                entry["label"] = label.strip()
            if provider_type is not None and provider_type.strip():
                entry["type"] = provider_type.strip().lower()
            if model is not None and model.strip():
                entry["model"] = model.strip()
            if api_key is not None and api_key.strip():
                entry["api_key"] = api_key.strip()
            if base_url is not None and base_url.strip():
                entry["base_url"] = base_url.strip()
        if active_provider:
            ap = active_provider.strip().lower()
            if ap in ("auto", "rule") or ap in self.providers:
                self.active_provider = ap
        return self.get_llm_config_view()

    # =========================================================================
    # LANGGRAPH WORKFLOW CONSTRUCTION
    # =========================================================================

    def _build_graph(self):
        workflow = StateGraph(InvestigationState)
        workflow.add_node("triage", self._node_triage)
        workflow.add_node("investigate", self._node_investigate)
        workflow.add_node("rag_lookup", self._node_rag_lookup)
        workflow.add_node("diagnose", self._node_diagnose)

        workflow.set_entry_point("triage")
        workflow.add_edge("triage", "investigate")
        workflow.add_edge("investigate", "rag_lookup")
        workflow.add_edge("rag_lookup", "diagnose")
        workflow.add_edge("diagnose", END)
        return workflow.compile()

    def _emit_step(self, state: InvestigationState, step: str, summary: str, payload: Any = None) -> List[Dict[str, Any]]:
        event = {
            "incident_id": state.get("incident_id"),
            "step": step,
            "status": "completed",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "summary": summary,
            "payload": payload,
        }
        steps = list(state.get("steps_log") or [])
        steps.append(event)
        if self._step_callback:
            try:
                self._step_callback(event)
            except Exception as e:
                print(f"⚠️ Step callback error: {e}")
        return steps

    # =========================================================================
    # STEP 1: TRIAGE (Topology + Alert Classification)
    # =========================================================================

    def _node_triage(self, state: InvestigationState) -> Dict[str, Any]:
        alert = state.get("alert") or {}
        query = (state.get("user_query") or "").strip()
        selected_node = (state.get("selected_node") or "").strip()
        reasons = alert.get("reasons") or []

        suspected = alert.get("suspected_component")
        combined_text = (query + " " + " ".join(reasons)).lower()

        if not suspected:
            if any(k in combined_text for k in ("overall", "whole infra", "all infra", "5g core health", "check 5g core", "recent incidents", "full infra", "system health")):
                suspected = "full-infra"
            elif any(k in combined_text for k in ("nrf", "deregistered", "alarm #4", "alarm 4", "ts 29.510", "discovery")):
                suspected = "niralos-nrf-01"
            elif any(k in combined_text for k in ("amf", "gnb", "gnodeb", "ue ", "ues", "n3iwf", "sctp", "alarm_id 37", "alarm 37", "handover")):
                suspected = "niralos-amf-01"
            elif any(k in combined_text for k in ("smf", "pfcp", "cause 54", "pdu session")):
                suspected = "niralos-smf-01"
            elif "nssf" in combined_text or "slice" in combined_text:
                suspected = "niralos-nssf-01"
            elif "udm" in combined_text:
                suspected = "niralos-udm-01"
            elif "udr" in combined_text:
                suspected = "niralos-udr-01"
            elif "ausf" in combined_text:
                suspected = "niralos-ausf-01"
            elif "pcf" in combined_text:
                suspected = "niralos-pcf-01"
            elif "nwdaf" in combined_text:
                suspected = "niralos-nwdaf-01"
            elif "sdn" in combined_text:
                suspected = "niralos-sdn-01"
            elif "timescale" in combined_text or "hypertable" in combined_text:
                suspected = "db-timescale"
            elif "mongo" in combined_text or "subscriber" in combined_text:
                suspected = "db-mongo"
            elif "mysql" in combined_text or "backend_db" in combined_text or "network_ai" in combined_text:
                suspected = "db-mysql"
            elif any(k in combined_text for k in ("upf", "packet", "drop", "gtp", "latency", "crash")):
                suspected = "niralos-upf-01"
            elif selected_node and selected_node != "ai-brain":
                suspected = selected_node
            else:
                suspected = "full-infra" if query else "niralos-upf-01"

        core_services = self.topology.get("core_services", {})
        svc_meta = core_services.get(suspected, core_services.get("full-infra", core_services.get("niralos-upf-01", {})))

        triage_info = {
            "suspected_component": suspected,
            "selected_node": selected_node or None,
            "role": svc_meta.get("role", "5G Core Network Function"),
            "interfaces": svc_meta.get("interfaces", []),
            "upstream": svc_meta.get("upstream", []),
            "downstream": svc_meta.get("downstream", []),
            "safe_remediations": svc_meta.get("safe_remediations", ["restart_service"]),
            "alert_type": alert.get("alert_type") or ("OPERATOR_QUERY" if query else "MANUAL_CHECK"),
            "risk_level": alert.get("risk_level", "WARNING"),
            "reasons": reasons if reasons else ([query] if query else ["General 5G Core health investigation"]),
        }

        summary = (
            f"Triaged incident to {suspected} ({triage_info['role']}); "
            f"interfaces={triage_info['interfaces']}, blast_radius={triage_info['upstream'] + triage_info['downstream']}."
        )
        steps = self._emit_step(state, "triage", summary, triage_info)
        return {"triage": triage_info, "steps_log": steps}

    # =========================================================================
    # STEP 2: INVESTIGATE (Call All 4 Plugins)
    # =========================================================================

    def _node_investigate(self, state: InvestigationState) -> Dict[str, Any]:
        triage = state.get("triage") or {}
        suspected = triage.get("suspected_component", "niralos-upf-01")
        live_net = bool(state.get("include_live_network", True))

        evidence: Dict[str, Any] = {
            "runtime": {},
            "logs": {},
            "databases": {},
            "apis": {},
        }

        # 1-4. Run Runtime, Logs, DBs, and REST APIs ALL IN PARALLEL (sub-second!)
        db_metrics = (
            "n3_n4_n6_interface_health",
            "upf_latency_health",
            "recent_alarms",
            "nf_status_overview",
            "pfcp_health",
            "ue_pdu_failures",
            "subscriber_summary",
            "slice_configurations",
            "recent_log_anomalies",
        )
        api_endpoints = (
            "smf_pfcp_status",
            "smf_pfcp_session_stats",
            "smf_throughput",
            "amf_gnb_ue_total_count",
            "amf_latency",
        )
        log_target = "niralos-upf-01" if suspected in ("full-infra", "db-timescale", "db-mongo", "db-mysql") else suspected

        def _fetch_logs():
            r = self.logs_plugin.fetch_service_logs(log_target, tail=80, max_lines=8)
            if r.get("status") != "ok":
                r = self.logs_plugin.fetch_file_logs(tail=120, max_lines=8)
            return r

        with ThreadPoolExecutor(max_workers=14) as pool:
            f_fleet = pool.submit(self.runtime_driver.list_services, True, False)
            f_logs = pool.submit(_fetch_logs)
            if live_net:
                f_db_health = pool.submit(self.db_plugin.health_check)
                db_futs = {m: pool.submit(self.db_plugin.run_db_metric, m, 5) for m in db_metrics}
                api_futs = {ep: pool.submit(self.api_plugin.fetch_api_stats, ep) for ep in api_endpoints}
            else:
                f_db_health = None
                db_futs = {}
                api_futs = {}

            try:
                fleet_res = f_fleet.result(timeout=4)
            except Exception as e:
                fleet_res = {"status": "error", "error": str(e), "data": {"services": []}}

            try:
                log_res = f_logs.result(timeout=4)
            except Exception as e:
                log_res = {"status": "error", "error": str(e)}

            fleet_services = (fleet_res.get("data") or {}).get("services", []) if fleet_res.get("status") == "ok" else []
            running_svcs = [s for s in fleet_services if str(s.get("status", "")).lower() == "running"]
            stopped_svcs = [s.get("name") for s in fleet_services if str(s.get("status", "")).lower() != "running"]
            restarted_svcs = [
                {
                    "name": s.get("name"),
                    "restarts": int(s.get("restart_count", 0) or 0),
                    "oom_killed": bool(s.get("oom_killed", False)),
                    "exit_code": int(s.get("exit_code", 0) or 0),
                    "started_at": s.get("started_at", ""),
                }
                for s in fleet_services
                if int(s.get("restart_count", 0) or 0) >= 1
            ]
            restarted_svcs.sort(key=lambda x: (-x["restarts"], str(x["name"])))
            flapping_svcs = [s for s in restarted_svcs if s["restarts"] >= 2]

            evidence["runtime"] = {
                "mode": fleet_res.get("mode", "unknown"),
                "total_containers": len(fleet_services),
                "running_containers": len(running_svcs),
                "stopped_containers": stopped_svcs,
                "restarted_containers": restarted_svcs,
                "flapping_containers": flapping_svcs,
            }

            if log_res.get("status") == "ok":
                d = log_res["data"]
                evidence["logs"] = {
                    "source": d.get("source"),
                    "crash_detected": d.get("crash_detected"),
                    "crash_locations": d.get("crash_locations", []),
                    "summary_metrics": d.get("summary_metrics", {}),
                    "sample_events": d.get("events", [])[:5],
                }
            else:
                evidence["logs"] = {"error": log_res.get("error")}

            if live_net:
                try:
                    db_hc = f_db_health.result(timeout=4)
                    evidence["databases"]["health"] = db_hc.get("databases", {})
                except Exception as e:
                    evidence["databases"]["health"] = {"error": str(e)}

                for m, fut in db_futs.items():
                    try:
                        m_res = fut.result(timeout=4)
                        evidence["databases"][m] = (
                            (m_res.get("data") or {}).get("rows", [])
                            if m_res.get("status") == "ok"
                            else {"error": m_res.get("error")}
                        )
                    except Exception as e:
                        evidence["databases"][m] = {"error": str(e)}

                for ep, fut in api_futs.items():
                    try:
                        a_res = fut.result(timeout=3)
                        evidence["apis"][ep] = (
                            (a_res.get("data") or {}).get("payload")
                            if a_res.get("status") == "ok"
                            else {"status": a_res.get("status"), "error": a_res.get("error")}
                        )
                    except Exception as e:
                        evidence["apis"][ep] = {"status": "error", "error": str(e)}
            else:
                evidence["databases"] = {"note": "live_network_disabled"}
                evidence["apis"] = {"note": "live_network_disabled"}

        summary = (
            f"Collected full-infra evidence for {suspected}: "
            f"containers={evidence['runtime']['running_containers']}/{evidence['runtime']['total_containers']} "
            f"(flapping={len(flapping_svcs)}), "
            f"log_crash={evidence['logs'].get('crash_detected')}, "
            f"db_metrics={len(evidence['databases'])}, api_checks={len(evidence['apis'])}."
        )
        steps = self._emit_step(state, "investigate", summary, {
            "containers": f"{evidence['runtime']['running_containers']}/{evidence['runtime']['total_containers']}",
            "stopped_containers": stopped_svcs,
            "flapping_containers": flapping_svcs,
            "crash_detected": evidence["logs"].get("crash_detected"),
            "crash_locations": evidence["logs"].get("crash_locations", []),
            "db_keys": list(evidence["databases"].keys()),
            "api_keys": list(evidence["apis"].keys()),
        })
        return {"evidence": evidence, "steps_log": steps}

    # =========================================================================
    # STEP 3: RAG LOOKUP (3GPP Cause Codes & NiralOS Runbooks)
    # =========================================================================

    def _node_rag_lookup(self, state: InvestigationState) -> Dict[str, Any]:
        triage = state.get("triage") or {}
        evidence = state.get("evidence") or {}
        alert = state.get("alert") or {}

        query_parts = [
            triage.get("suspected_component", ""),
            " ".join(triage.get("reasons", [])),
            " ".join(evidence.get("logs", {}).get("crash_locations", [])),
        ]
        if evidence.get("logs", {}).get("crash_detected"):
            query_parts.append("binary corruption crash context.c gtp-path.c")
        if alert.get("snapshot", {}).get("packet_drop_pct", 0) >= 1.0:
            query_parts.append("UPF GTP-U packet drop silent degradation")
        if alert.get("snapshot", {}).get("pfcp_associated") is False:
            query_parts.append("PFCP N4 association drop SMF UPF Cause 54")

        rag_query = " ".join(p for p in query_parts if p).strip() or "5G Core UPF troubleshooting"
        rag_resp = self.rag_store.search_runbooks(rag_query, top_k=3)
        matches = rag_resp.get("results", [])

        top_refs = [f"{m['source']} -> {m['section']}" for m in matches]
        summary = f"Retrieved {len(matches)} runbook/3GPP references for query '{rag_query[:80]}': {top_refs}"
        steps = self._emit_step(state, "rag_lookup", summary, {"query": rag_query, "references": top_refs})
        return {"rag_query": rag_query, "rag_matches": matches, "steps_log": steps}

    # =========================================================================
    # STEP 4: DIAGNOSE & RECOMMEND FIX (Hermes / Nemotron + Safe Fallback)
    # =========================================================================

    def _node_diagnose(self, state: InvestigationState) -> Dict[str, Any]:
        triage = state.get("triage") or {}
        evidence = state.get("evidence") or {}
        rag_matches = state.get("rag_matches") or []
        alert = state.get("alert") or {}

        llm_result = self._call_hermes_llm(triage, alert, evidence, rag_matches, state.get("chat_history") or [])
        if llm_result:
            diagnosis = llm_result
            if "llm_mode" not in diagnosis:
                base_url = str(self.llm_cfg.get("base_url", ""))
                diagnosis["llm_mode"] = "nemotron_120b_live" if "nvidia.com" in base_url else "hermes_live"
        else:
            diagnosis = self._deterministic_diagnosis(triage, alert, evidence, rag_matches)
            diagnosis["llm_mode"] = "deterministic_fallback"

        diagnosis["incident_id"] = state.get("incident_id")
        diagnosis["timestamp"] = datetime.now(timezone.utc).isoformat()

        summary = (
            f"Diagnosis complete ({diagnosis['llm_mode']}): "
            f"{diagnosis.get('root_cause', 'Unknown')[:120]} "
            f"[confidence={diagnosis.get('confidence')}, action={diagnosis.get('recommended_action', {}).get('action')}]"
        )
        steps = self._emit_step(state, "diagnose", summary, diagnosis)
        return {"diagnosis": diagnosis, "steps_log": steps}

    def _call_hermes_llm(
        self,
        triage: Dict[str, Any],
        alert: Dict[str, Any],
        evidence: Dict[str, Any],
        rag_matches: List[Dict[str, Any]],
        chat_history: Optional[List[Dict[str, str]]] = None,
    ) -> Optional[Dict[str, Any]]:
        if self.active_provider == "rule":
            return None

        rag_context = "\n".join(
            f"- [{m['source']} | {m['section']}]: {m['content'][:260]}" for m in rag_matches[:2]
        )

        system_prompt = (
            "You are NIRAL AI (powered by Hermes + Nemotron 3.5 / Gemini), a sharp Senior 5G Core (NiralOS / 3GPP) AIOps Copilot. "
            "STRICT DOMAIN BOUNDARY: You ONLY answer questions about 5G Core (NiralOS), RAN (gNodeBs/UEs), Docker/K8s containers, databases (TimescaleDB/MongoDB/MySQL), REST APIs, logs, alarms, forecasts, and 3GPP troubleshooting. "
            "If the user asks anything unrelated, off-topic, personal, or dummy/nonsense, firmly refuse in chat_answer, explain you are strictly scoped to 5G Core infrastructure AIOps, and set recommended_action.action='no_action'. "
            "IMPORTANT: Do NOT call any sandbox shell, file, or web tools — all live 5G Core telemetry is already provided in the user message. "
            "Follow this 4-tier remediation policy (always pick the LOWEST-disruption action needed): "
            "Tier 0 'no_action': healthy or off-topic; Tier 1 'inspect_only': minor warning; "
            "Tier 2 'sdn_reroute': UPF N3/N6 data-plane drop >=5% while running; "
            "Tier 3 'restart_service': ONLY if crashed/stopped, OOM-killed, crash-loop >=3 restarts, or PFCP broken. "
            "Respond ONLY with a single valid JSON object with keys: "
            "chat_answer (concise plain-English answer in 2-4 sentences or short bullets), "
            "root_cause (string), confidence (0.0-1.0), severity (NORMAL|WARNING|CRITICAL), "
            "suspected_component (string), rag_reference (string), suggested_fix (one concise, actionable sentence, ideally under 25 words), "
            "recommended_action ({action: 'no_action'|'inspect_only'|'sdn_reroute'|'restart_service', target: string, requires_approval: true}), "
            "evidence_summary (list of concise strings), follow_ups (list of 2-3 short next questions)."
        )

        # Build a compact, high-signal telemetry summary (~1.5KB) so all LLMs respond fast
        rt = evidence.get("runtime") or {}
        dbs = evidence.get("databases") or {}
        apis = evidence.get("apis") or {}
        db_h = dbs.get("health") if isinstance(dbs.get("health"), dict) else {}
        alarms = (dbs.get("recent_alarms") or [])[:3] if isinstance(dbs.get("recent_alarms"), list) else []
        n3_latest = (dbs.get("n3_n4_n6_interface_health") or [])[:3] if isinstance(dbs.get("n3_n4_n6_interface_health"), list) else []
        compact_evidence = {
            "containers": f"{rt.get('running_containers', 0)}/{rt.get('total_containers', 0)} running",
            "stopped": rt.get("stopped_containers", []),
            "restarted": (rt.get("restarted_containers") or [])[:4],
            "databases_online": {k: bool(v.get("healthy")) for k, v in db_h.items() if isinstance(v, dict)},
            "upf_latest_interfaces": [
                {"if": r.get("interface_name"), "drops": r.get("total_drops"), "drop_pct": r.get("drop_rate_pct")}
                for r in n3_latest if isinstance(r, dict)
            ],
            "pfcp": ((apis.get("smf_pfcp_status") or {}).get("pfcpStatus") or [{}])[0] if isinstance(apis.get("smf_pfcp_status"), dict) else None,
            "amf_counts": apis.get("amf_gnb_ue_total_count") if isinstance(apis.get("amf_gnb_ue_total_count"), dict) else None,
            "latest_alarms": [
                {"id": a.get("alarm_id"), "lvl": a.get("alarm_level"), "nf": a.get("nf_name"), "reason": a.get("reason")}
                for a in alarms if isinstance(a, dict)
            ],
            "logs": {
                "crash_detected": (evidence.get("logs") or {}).get("crash_detected"),
                "crash_locations": (evidence.get("logs") or {}).get("crash_locations", [])[:3],
                "sample": [e.get("message", "")[:100] for e in ((evidence.get("logs") or {}).get("sample_events") or [])[:2]],
            },
        }

        recent_turns = [
            {"role": str(m.get("role", "user")), "content": str(m.get("content", ""))[:400]}
            for m in (chat_history or [])[-6:]
            if isinstance(m, dict) and m.get("content")
        ]
        user_payload = {
            "conversation_history": recent_turns,
            "current_question_or_event": triage.get("reasons"),
            "suspected_component": triage.get("suspected_component"),
            "alert_snapshot": alert.get("snapshot"),
            "live_telemetry": compact_evidence,
            "rag_runbooks": rag_context,
        }
        user_json = json.dumps(user_payload, default=str)[:9000]

        # Build provider execution order: fast Nemotron 3.5 -> Gemini 3 Flash -> Hermes VM3 -> custom
        default_order = [k for k in ("nvidia", "gemini", "hermes") if k in self.providers] + [
            k for k in self.providers if k not in ("nvidia", "gemini", "hermes")
        ]
        if self.active_provider in self.providers:
            order = [self.active_provider] + [k for k in default_order if k != self.active_provider]
        else:
            order = default_order

        mode_names = {
            "hermes": "hermes_live",
            "nvidia": "nemotron_120b_live",
            "gemini": "gemini_live",
        }
        temp = float(self.llm_cfg.get("temperature", 0.1))

        for pid in order:
            p = self.providers.get(pid) or {}
            p_type = str(p.get("type", "openai_compatible")).lower()
            p_url = str(p.get("base_url", "")).rstrip("/")
            p_key = str(p.get("api_key", ""))
            p_model = str(p.get("model", ""))
            p_timeout = float(p.get("timeout_seconds", self.llm_cfg.get("timeout_seconds", 25)))

            if not p_url or p_key in ("", "not-required", "ollama"):
                continue

            try:
                if p_type == "gemini_native":
                    url = f"{p_url}/models/{p_model}:generateContent?key={p_key}"
                    g_body = {
                        "systemInstruction": {"parts": [{"text": system_prompt}]},
                        "contents": [{"role": "user", "parts": [{"text": user_json}]}],
                        "generationConfig": {
                            "temperature": temp,
                            "maxOutputTokens": 900,
                            "responseMimeType": "application/json",
                            "thinkingConfig": {"thinkingBudget": 0},
                        },
                    }
                    with httpx.Client(timeout=p_timeout) as client:
                        resp = client.post(url, headers={"Content-Type": "application/json"}, json=g_body)
                    if resp.status_code != 200:
                        continue
                    g_data = resp.json()
                    parts = (((g_data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                    content = "".join(str(pt.get("text", "")) for pt in parts if isinstance(pt, dict))
                else:
                    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {p_key}"}
                    payload_body: Dict[str, Any] = {
                        "model": p_model,
                        "temperature": temp,
                        "max_tokens": 900,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_json},
                        ],
                    }
                    if "nemotron" in p_model.lower():
                        payload_body["chat_template_kwargs"] = {"enable_thinking": False}
                    with httpx.Client(timeout=p_timeout) as client:
                        resp = client.post(f"{p_url}/chat/completions", headers=headers, json=payload_body)
                    if resp.status_code != 200:
                        continue
                    data = resp.json()
                    if (data.get("hermes") or {}).get("failed"):
                        continue
                    choice = (data.get("choices") or [{}])[0]
                    if choice.get("finish_reason") == "error":
                        continue
                    content = (choice.get("message") or {}).get("content", "")

                parsed = _extract_json_block(content)
                if parsed and "root_cause" in parsed:
                    parsed["llm_mode"] = mode_names.get(pid, f"{pid}_live")
                    parsed["llm_provider"] = pid
                    parsed["llm_model"] = p_model
                    return parsed
            except Exception:
                continue
        return None

    def _deterministic_diagnosis(
        self,
        triage: Dict[str, Any],
        alert: Dict[str, Any],
        evidence: Dict[str, Any],
        rag_matches: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Evidence-grounded fallback diagnosis when Hermes API key is unset or unreachable."""
        suspected = triage.get("suspected_component", "niralos-upf-01")
        reasons = triage.get("reasons") or []
        snap = alert.get("snapshot") or {}
        top_rag = rag_matches[0] if rag_matches else None
        rag_ref = f"{top_rag['source']} -> {top_rag['section']}" if top_rag else "N/A"

        pkt_drop = float(snap.get("packet_drop_pct", 0.0) or 0.0)
        upf_lat = float(snap.get("upf_latency_ms", 0.0) or 0.0)
        pfcp_ok = snap.get("pfcp_associated", True)
        crash_locs = evidence.get("logs", {}).get("crash_locations", [])
        log_crash = bool(evidence.get("logs", {}).get("crash_detected"))

        # Also extract live full-infra evidence when present (for operator queries & live infra checks)
        rt = evidence.get("runtime") or {}
        dbs = evidence.get("databases") or {}
        apis = evidence.get("apis") or {}
        stopped = rt.get("stopped_containers") or []
        flapping = rt.get("flapping_containers") or []
        db_health = dbs.get("health") if isinstance(dbs.get("health"), dict) else {}
        down_dbs = [k for k, v in db_health.items() if isinstance(v, dict) and not v.get("healthy")]

        n3_rows = dbs.get("n3_n4_n6_interface_health") if isinstance(dbs.get("n3_n4_n6_interface_health"), list) else []
        # Match server.py: use ONLY latest 1-minute bucket on N3/N6 user plane (never stale 15m N4 PFCP retries)
        latest_b = n3_rows[0].get("bucket") if (n3_rows and isinstance(n3_rows[0], dict)) else None
        latest_n3 = [r for r in n3_rows if isinstance(r, dict) and r.get("bucket") == latest_b] if latest_b else []
        live_drops = [
            float(r["drop_rate_pct"])
            for r in latest_n3
            if str(r.get("interface_name", "")).upper() in ("N3", "N6") and r.get("drop_rate_pct") is not None
        ]
        if pkt_drop == 0.0 and live_drops:
            pkt_drop = round(max(live_drops), 3)

        alarms = dbs.get("recent_alarms") if isinstance(dbs.get("recent_alarms"), list) else []
        pfcp_payload = apis.get("smf_pfcp_status") if isinstance(apis.get("smf_pfcp_status"), dict) else {}
        pfcp_list = pfcp_payload.get("pfcpStatus") or []
        live_pfcp_state = pfcp_list[0].get("nfStatus") if pfcp_list else None
        if pfcp_ok is True and live_pfcp_state and live_pfcp_state != "PFCP_Associated":
            pfcp_ok = False

        amf_tot = apis.get("amf_gnb_ue_total_count") if isinstance(apis.get("amf_gnb_ue_total_count"), dict) else {}
        gnb_row = (amf_tot.get("gnb") or [{}])[0] if amf_tot else {}
        common_row = (amf_tot.get("common") or [{}])[0] if amf_tot else {}

        if pkt_drop >= 1.0 or upf_lat >= 20.0:
            target = suspected if "upf" in suspected else "niralos-upf-01"
            root_cause = (
                f"Silent UPF GTP-U data-plane degradation on {target}: "
                f"pod remains Running while packet drop reached {pkt_drop}% and UPF latency hit {upf_lat} ms."
            )
            suggested_fix = (
                f"Reroute GTP-U N3 traffic via SDN controller or execute an approved restart of '{target}', "
                "then verify N3/N6 drops return to <0.1% in TimescaleDB n3_n4_n6_stats."
            )
            action = {"action": "sdn_reroute", "target": target, "requires_approval": True}
            confidence = 0.94
            severity = "CRITICAL" if (pkt_drop >= 5.0 or upf_lat >= 50.0) else "WARNING"
        elif pfcp_ok is False:
            root_cause = (
                f"PFCP N4 control-plane desynchronization between SMF and UPF ({suspected}): "
                f"SMF reports UPF is {live_pfcp_state or 'not PFCP_Associated'}."
            )
            suggested_fix = (
                "Verify N4 UDP/8805 reachability and execute an approved restart of 'niralos-upf-01' "
                "to re-establish PFCP Association with SMF."
            )
            action = {"action": "restart_service", "target": "niralos-upf-01", "requires_approval": True}
            confidence = 0.92
            severity = "CRITICAL"
        elif log_crash or crash_locs:
            loc_str = ", ".join(crash_locs[:3]) if crash_locs else "UPF C-module / binary log corruption"
            root_cause = f"UPF crash signature / binary corruption detected ({loc_str}) on {suspected}."
            suggested_fix = (
                f"Approve restart of '{suspected}' to clear corrupted URR/GTP-U memory pools "
                f"and inspect {loc_str}."
            )
            action = {"action": "restart_service", "target": suspected, "requires_approval": True}
            confidence = 0.93
            severity = "CRITICAL"
        elif down_dbs or suspected.startswith("db-"):
            target_db = ", ".join(down_dbs) if down_dbs else suspected
            root_cause = (
                f"Database connectivity issue detected on {target_db} (192.168.2.7)."
                if down_dbs
                else f"Database layer healthy ({len(db_health) - len(down_dbs)}/{len(db_health)} online); inspected {suspected}."
            )
            suggested_fix = (
                f"Verify container/service health and TCP ports for {target_db} on 192.168.2.7."
                if down_dbs
                else "No database remediation required; continue monitoring query latency and disk usage."
            )
            action = {"action": "inspect_only", "target": suspected, "requires_approval": True}
            confidence = 0.90 if down_dbs else 0.86
            severity = "CRITICAL" if down_dbs else "NORMAL"
        elif stopped or flapping:
            flap_str = ", ".join(f"{f['name']} ({f['restarts']}x)" for f in flapping)
            stop_str = ", ".join(stopped)
            target_svc = stopped[0] if stopped else flapping[0]["name"]
            root_cause = (
                f"5G Core container instability on 192.168.2.7: "
                + (f"Stopped=[{stop_str}] " if stop_str else "")
                + (f"Flapping/CrashLoop=[{flap_str}]" if flap_str else "")
            ).strip()
            suggested_fix = (
                f"Inspect Docker logs for '{target_svc}' (check OOMKill/config/NRF heartbeat) "
                f"and approve a controlled restart if the service fails to stabilize."
            )
            action = {"action": "restart_service", "target": target_svc, "requires_approval": True}
            confidence = 0.91
            severity = "CRITICAL"
        elif "nrf" in suspected:
            nrf_alarm = next((a for a in alarms if "nrf" in str(a.get("nf_name", "")).lower() or "deregister" in str(a.get("reason", "")).lower()), None)
            root_cause = (
                f"NRF NF registration/heartbeat issue on {suspected}: {nrf_alarm.get('reason')} ({nrf_alarm.get('destination_ip')})."
                if nrf_alarm
                else f"NRF discovery service inspected ({suspected}); {len(alarms)} recent core alarms reviewed."
            )
            suggested_fix = (
                "Verify SBI HTTP/2 heartbeat (3GPP TS 29.510) between NF and niralos-nrf-1, "
                "and confirm the NF re-registers in backend_db.nf_status."
            )
            action = {"action": "restart_service", "target": "niralos-nrf-01", "requires_approval": True}
            confidence = 0.89
            severity = "WARNING" if nrf_alarm else "NORMAL"
        elif "amf" in suspected:
            root_cause = (
                f"AMF signaling / N2 gNodeB status on {suspected}: "
                f"gNodeBs={gnb_row.get('gnbCount', 0)}, Active UEs={gnb_row.get('Activegnbuecount', 0)}, "
                f"Idle UEs={gnb_row.get('gnbidleUeCount', 0)}, Total Sessions={common_row.get('activeTotalUeSession', 0)}. "
                + ("; ".join(reasons) if reasons else "")
            ).strip()
            suggested_fix = (
                "Verify gNodeB SCTP (port 38412) reachability and AMF latency; "
                f"if sockets are wedged, approve restart of '{suspected}'."
            )
            action = {"action": "restart_service", "target": suspected, "requires_approval": True}
            confidence = 0.88
            severity = triage.get("risk_level", "WARNING")
        elif suspected == "full-infra":
            total_c = rt.get("total_containers", 0)
            run_c = rt.get("running_containers", 0)
            healthy_db_cnt = sum(1 for v in db_health.values() if isinstance(v, dict) and v.get("healthy"))
            root_cause = (
                f"Full 5G Core Infrastructure Audit (192.168.2.7): "
                f"Docker={run_c}/{total_c} running, DBs={healthy_db_cnt}/{len(db_health) or 4} online, "
                f"gNodeBs={gnb_row.get('gnbCount', 0)}, Active/Idle UEs={gnb_row.get('Activegnbuecount', 0)}/{gnb_row.get('gnbidleUeCount', 0)}, "
                f"Sessions={common_row.get('activeTotalUeSession', 0)}, PFCP={live_pfcp_state or 'OK'}, "
                f"UPF Drop={pkt_drop}%, Recent Alarms={len(alarms)}."
            )
            suggested_fix = (
                f"Review the {len(alarms)} recent alarm(s) in the Incidents tab and monitor UPF/AMF trends in Analytics."
                if alarms
                else "All 5G Core containers, databases, and control/data-plane links are operating within nominal thresholds."
            )
            action = {"action": "inspect_only", "target": "full-infra", "requires_approval": True}
            confidence = 0.90
            severity = "WARNING" if alarms else "NORMAL"
        else:
            root_cause = "; ".join(reasons) if reasons else f"Telemetry audit completed for {suspected}."
            suggested_fix = f"Inspect {suspected} telemetry and logs; restart service if degradation persists."
            action = {"action": "inspect_only", "target": suspected, "requires_approval": True}
            confidence = 0.84
            severity = triage.get("risk_level", "WARNING")

        evidence_summary = list(reasons)
        restarted = rt.get("restarted_containers") or []
        if restarted:
            rst_line = ", ".join(f"{r['name']} ({r['restarts']}x, OOM={r['oom_killed']})" for r in restarted[:4])
            evidence_summary.append(f"Docker container restarts (192.168.2.7:2375): {rst_line}")
        if pkt_drop >= 1.0:
            evidence_summary.append(f"TimescaleDB n3_n4_n6_stats: UPF packet drop = {pkt_drop}% (triggers RED alert when >=5%)")
        if alarms:
            a0 = alarms[0]
            evidence_summary.append(f"Latest MySQL alarm: #{a0.get('alarm_id')} [{a0.get('alarm_level')}] {a0.get('nf_name')} -> {a0.get('reason')}")
        sample_logs = (evidence.get("logs") or {}).get("sample_events") or []
        if sample_logs:
            ev0 = sample_logs[0]
            evidence_summary.append(f"Live log sample: [{ev0.get('severity', 'WARN')}] {str(ev0.get('message', ''))[:110]}")
        if rag_ref != "N/A":
            evidence_summary.append(f"Matched RAG Runbook: {rag_ref}")
        if crash_locs:
            evidence_summary.append(f"Crash source locations: {', '.join(crash_locs[:3])}")

        # Enrich root_cause with restart & red-status explanation when operator asks about restarts or red nodes
        q_low = " ".join(reasons).lower()
        if ("restart" in q_low or "red" in q_low or "flap" in q_low) and (restarted or alarms):
            extra_parts = []
            if restarted:
                top_r = ", ".join(f"{r['name']} ({r['restarts']}x, OOM={r['oom_killed']})" for r in restarted[:3])
                extra_parts.append(f"Container restarts detected via Docker: {top_r}.")
            if alarms:
                a0 = alarms[0]
                extra_parts.append(f"Latest core alarm: #{a0.get('alarm_id')} on {a0.get('nf_name')} — {a0.get('reason')}.")
            if pkt_drop >= 5.0:
                extra_parts.append(f"Node is highlighted RED because UPF N3/N4/N6 packet drop hit {pkt_drop}% (>=5% critical threshold).")
            extra_txt = " ".join(extra_parts)
            if extra_txt and extra_txt not in root_cause:
                root_cause = f"{root_cause} {extra_txt}"

        # Build a clear, ChatGPT-style plain-English answer directly addressing the user's question
        total_c = int(rt.get("total_containers", 0) or 0)
        run_c = int(rt.get("running_containers", 0) or 0)
        healthy_db_cnt = sum(1 for v in db_health.values() if isinstance(v, dict) and v.get("healthy"))
        total_db_cnt = len(db_health) if db_health else 4
        gnb_cnt = gnb_row.get("gnbCount", 0)
        act_ues = gnb_row.get("Activegnbuecount", 0)
        idle_ues = gnb_row.get("gnbidleUeCount", 0)
        tot_sess = common_row.get("activeTotalUeSession", 0)
        subs_rows = dbs.get("subscriber_summary") if isinstance(dbs.get("subscriber_summary"), list) else []
        sub_cnt = subs_rows[0].get("estimated_count", 0) if subs_rows else 0
        slice_rows = dbs.get("slice_configurations") if isinstance(dbs.get("slice_configurations"), list) else []

        q_raw = (reasons[0] if reasons else "").strip()
        q_low = " ".join(reasons).lower()
        is_alert_trigger = bool(alert and alert.get("alert_type") and alert.get("alert_type") != "OPERATOR_QUERY")

        follow_ups = ["Check 5G core health", "Why did SMF restart?", "Review recent incidents"]

        if is_alert_trigger:
            chat_answer = (
                f"**Alert detected on `{suspected}` ({severity}):**\n"
                f"{root_cause}\n\n"
                f"**Recommended next step:** {suggested_fix}"
            )
            follow_ups = ["What caused this issue?", "Check 5G core health", "Show recent alarms"]
        elif any(k in q_low for k in ("health", "status", "overall", "summary", "how is", "check 5g")):
            status_word = "mostly healthy with minor warnings" if (restarted or alarms or pkt_drop >= 1.0) else "healthy and operating normally"
            lines = [
                f"Your 5G Core on **192.168.2.7** is currently **{status_word}**:",
                f"- **Containers:** {run_c}/{total_c} running" + (f" (stopped: {', '.join(stopped)})" if stopped else " (all up)"),
                f"- **Databases:** {healthy_db_cnt}/{total_db_cnt} online (TimescaleDB, MongoDB, MySQL)",
                f"- **Data Plane (UPF):** Packet loss is **{pkt_drop:.2f}%** · PFCP N4 link is **{live_pfcp_state or 'Associated'}**",
                f"- **RAN & Subscribers:** **{gnb_cnt}** gNodeBs, **{act_ues}** active UEs ({idle_ues} idle), **{sub_cnt}** provisioned subscribers, **{len(slice_rows)}** slice(s)",
            ]
            if restarted:
                top_r = ", ".join(f"{r['name']} ({r['restarts']}x)" for r in restarted[:3])
                lines.append(f"- **Recent Restarts to Watch:** {top_r}")
            if alarms:
                a0 = alarms[0]
                lines.append(f"- **Latest Alarm:** #{a0.get('alarm_id')} on `{a0.get('nf_name')}` — {a0.get('reason')}")
            chat_answer = "\n".join(lines)
            follow_ups = ["Why did SMF restart?", "Explain current packet loss", "Review recent incidents"]
        elif any(k in q_low for k in ("restart", "crash", "flap", "red", "down", "why")):
            lines = []
            if restarted:
                top_r = ", ".join(f"**{r['name']}** ({r['restarts']}x, OOM={r['oom_killed']})" for r in restarted[:4])
                lines.append(f"Here is what I found across your live 5G Core containers and logs:")
                lines.append(f"- **Container Restarts:** {top_r}")
            else:
                lines.append(f"All **{run_c}/{total_c}** 5G Core containers are currently running with **0 active restarts**.")
            if pkt_drop >= 1.0:
                lines.append(f"- **UPF Packet Loss:** Currently **{pkt_drop:.2f}%** (nodes highlight **RED** when packet loss ≥ 5% or a container crashes).")
            else:
                lines.append(f"- **UPF Packet Loss:** Currently **0.00%** (healthy).")
            if alarms:
                a0 = alarms[0]
                lines.append(f"- **Latest Core Alarm:** #{a0.get('alarm_id')} (`{a0.get('alarm_level')}`) on **{a0.get('nf_name')}** — *{a0.get('reason')}*.")
            if crash_locs:
                lines.append(f"- **Code/Log Location:** `{', '.join(crash_locs[:3])}`")
            lines.append(f"\n**Recommended action:** {suggested_fix}")
            chat_answer = "\n".join(lines)
            follow_ups = ["Check 5G core health", "Review recent incidents", "What is PFCP status?"]
        elif any(k in q_low for k in ("packet", "loss", "drop", "latency", "upf", "throughput")):
            state_txt = "healthy (0% drops)" if pkt_drop < 1.0 else ("elevated warning" if pkt_drop < 5.0 else "critical degradation")
            chat_answer = (
                f"**UPF Data Plane Summary ({state_txt}):**\n"
                f"- **N3/N4/N6 Packet Loss:** **{pkt_drop:.2f}%** (from TimescaleDB `n3_n4_n6_stats`)\n"
                f"- **UPF Latency:** **{upf_lat:.2f} ms**\n"
                f"- **PFCP N4 Link (SMF ↔ UPF):** **{live_pfcp_state or 'PFCP_Associated'}**\n\n"
                + (f"**Recommendation:** {suggested_fix}" if pkt_drop >= 1.0 else "No packet loss remediation is needed right now.")
            )
            follow_ups = ["Check 5G core health", "How many UEs are connected?", "Why did SMF restart?"]
        elif any(k in q_low for k in ("ue", "gnb", "gnodeb", "subscriber", "slice", "session")):
            chat_answer = (
                f"**RAN, UE & Slice Capacity:**\n"
                f"- **Connected gNodeBs:** **{gnb_cnt}**\n"
                f"- **Active / Idle UEs:** **{act_ues}** active / **{idle_ues}** idle (**{tot_sess}** total sessions)\n"
                f"- **Provisioned Subscribers (MongoDB):** **{sub_cnt}**\n"
                f"- **Configured Slices:** **{len(slice_rows)}**"
            )
            follow_ups = ["Check 5G core health", "Explain current packet loss", "Review recent incidents"]
        elif any(k in q_low for k in ("incident", "alarm", "alert", "error", "issue")):
            if alarms or restarted:
                lines = [f"Here are the most recent issues tracked on **192.168.2.7**:"]
                for a in alarms[:3]:
                    lines.append(f"- **Alarm #{a.get('alarm_id')} ({a.get('alarm_level')}):** `{a.get('nf_name')}` — {a.get('reason')} ({a.get('destination_ip', '')})")
                if restarted:
                    lines.append(f"- **Container Restarts:** " + ", ".join(f"{r['name']} ({r['restarts']}x)" for r in restarted[:3]))
                lines.append("\nYou can click any item in the **Incidents** tab or click **Restarts** on a 3D node to inspect full logs.")
                chat_answer = "\n".join(lines)
            else:
                chat_answer = "There are **no active critical alarms or container crashes** right now. All 5G Core services are running normally."
            follow_ups = ["Why did SMF restart?", "Check 5G core health", "Explain current packet loss"]
        elif any(k in q_low for k in ("pfcp", "n4", "smf")):
            chat_answer = (
                f"**SMF & PFCP N4 Control Plane:**\n"
                f"- **PFCP Association State:** **{live_pfcp_state or 'PFCP_Associated'}**\n"
                f"- **SMF Container:** {'Running' if 'niralos-smf-1' not in stopped else 'DOWN'}\n"
                + (f"- **Note:** {root_cause}" if severity != "NORMAL" else "- Control plane signaling between SMF and UPF is healthy.")
            )
            follow_ups = ["Why did SMF restart?", "Explain current packet loss", "Check 5G core health"]
        else:
            chat_answer = (
                f"**Analysis for `{suspected}`:**\n"
                f"{root_cause}\n\n"
                f"**Suggested Next Step:** {suggested_fix}"
            )

        return {
            "chat_answer": chat_answer,
            "root_cause": root_cause,
            "confidence": confidence,
            "severity": severity,
            "suspected_component": suspected,
            "rag_reference": rag_ref,
            "suggested_fix": suggested_fix,
            "recommended_action": action,
            "evidence_summary": evidence_summary,
            "follow_ups": follow_ups,
        }

    # =========================================================================
    # STRICT 5G / INFRASTRUCTURE DOMAIN GUARDRAIL
    # =========================================================================

    _INFRA_KEYWORDS = {
        "5g", "core", "infra", "infrastructure", "niral", "niralos", "telecom", "aiops",
        "amf", "smf", "upf", "nrf", "nssf", "udm", "udr", "ausf", "pcf", "bsf", "scp", "nef", "nwdaf", "sdn",
        "gnb", "gnodeb", "ran", "ue", "ues", "imsi", "pdu", "slice", "slices", "plmn", "tac", "n3iwf",
        "pfcp", "gtp", "gtpu", "gtp-u", "ngap", "sbi", "n1", "n2", "n3", "n4", "n6", "n11", "nnrf", "nudr", "3gpp",
        "packet", "packets", "drop", "drops", "loss", "latency", "throughput", "bps", "kbps", "mbps", "gbps", "pps", "traffic", "ping",
        "docker", "container", "containers", "pod", "pods", "k8s", "kubernetes", "cpu", "memory", "ram", "oom",
        "restart", "restarts", "restarted", "crash", "crashed", "segfault", "flap", "flapping", "down", "offline", "online",
        "status", "health", "healthy", "degraded", "critical", "warning", "red", "yellow", "slow", "spike",
        "log", "logs", "error", "errors", "warn", "alarm", "alarms", "alert", "alerts", "incident", "incidents",
        "anomaly", "anomalies", "predict", "prediction", "predictions", "forecast", "mtbf", "backtest", "benchmark",
        "db", "database", "databases", "mysql", "mongo", "mongodb", "timescale", "timescaledb", "postgres", "hypertable", "sess_stats",
        "api", "apis", "endpoint", "rest", "port", "9090", "9091", "9094", "2375", "192.168",
        "network", "node", "nodes", "link", "links", "topology", "service", "services", "server", "controller",
        "hermes", "nemotron", "rag", "runbook", "triage", "diagnose", "investigate", "remediate", "reroute", "fix",
        "issue", "issues", "problem", "subscriber", "subscribers", "handover", "session", "sessions",
        "registration", "deregister", "deregistered", "heartbeat", "restoration", "core dump", "coredump",
    }

    _OFFTOPIC_BLOCK_WORDS = {
        "joke", "jokes", "poem", "poetry", "song", "lyrics", "story", "recipe", "cook", "cooking", "biryani", "pizza",
        "weather", "forecast weather", "cricket", "football", "soccer", "ipl", "movie", "movies", "actor", "actress",
        "president", "prime minister", "capital of", "geography", "history", "girlfriend", "boyfriend", "love",
        "dating", "horoscope", "astrology", "homework", "essay", "translate", "bitcoin", "crypto", "stock market",
        "riddle", "trivia", "game", "chess", "sing", "dance", "meme",
    }

    _FOLLOWUP_PHRASES = (
        "why", "how", "explain", "more", "detail", "details", "should i", "can i", "wait", "monitor",
        "proceed", "what next", "what happened", "what caused", "is it", "are they", "which one",
        "elaborate", "recommend", "action", "safe", "check it", "show me", "continue", "summary", "summarize",
    )

    _GREETINGS = {"hi", "hello", "hey", "hii", "hola", "good morning", "good afternoon", "good evening", "namaste"}

    def _classify_domain_query(
        self,
        user_query: str,
        chat_history: Optional[List[Dict[str, str]]] = None,
    ) -> str:
        """Return 'allow', 'greeting', or 'reject' to keep NIRAL AI strictly scoped to 5G Core infra."""
        raw = (user_query or "").strip()
        if not raw:
            return "allow"
        low = raw.lower()
        clean = re.sub(r"[^a-z0-9\s\-\.\:]", " ", low).strip()
        tokens = set(clean.split())

        if clean in self._GREETINGS or (len(tokens) <= 2 and tokens.issubset(self._GREETINGS | {"niral", "ai", "there", "bro", "sir"})):
            return "greeting"

        # Explicit off-topic topics are ALWAYS rejected even if chat_history exists
        if any(w in low for w in self._OFFTOPIC_BLOCK_WORDS):
            return "reject"

        # Check domain keywords (token match or phrase match)
        if tokens & self._INFRA_KEYWORDS:
            return "allow"
        if any(k in low for k in ("192.168", "niralos", "gnodeb", "gtp-u", "core dump", "packet loss", "5g core", "sess_stats")):
            return "allow"

        # Allow short contextual follow-ups ONLY when there is active prior 5G conversation history
        if chat_history and len(clean) <= 90 and any(p in low for p in self._FOLLOWUP_PHRASES):
            return "allow"

        return "reject"

    # =========================================================================
    # PUBLIC ENTRY POINTS
    # =========================================================================

    def investigate(
        self,
        alert: Optional[Dict[str, Any]] = None,
        user_query: str = "",
        selected_node: str = "",
        chat_history: Optional[List[Dict[str, str]]] = None,
        include_live_network: bool = True,
        on_step: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        """Run the full 4-step LangGraph investigation and return diagnosis + trace."""
        incident_id = f"INC-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"

        # Strict domain guardrail for operator questions (alerts always proceed)
        if not alert and user_query:
            verdict = self._classify_domain_query(user_query, chat_history)
            if verdict in ("reject", "greeting"):
                if verdict == "greeting":
                    msg = (
                        "Hello! I'm **NIRAL AI**, your 5G Core AIOps Copilot. "
                        "Ask me anything about your live 5G Core NFs (`AMF`, `SMF`, `UPF`, `NRF`, `UDR`), "
                        "gNodeBs/UEs, Docker containers, packet loss, restarts, databases, or 3GPP runbooks."
                    )
                    rc_txt = "Greeting acknowledged — awaiting 5G Core infrastructure query."
                else:
                    msg = (
                        "**Out of Scope:** I am **NIRAL AI**, strictly restricted to your **5G Core infrastructure, "
                        "RAN (gNodeBs/UEs), Docker containers, databases, live logs, alarms, forecasts, and 3GPP troubleshooting**.\n\n"
                        "Please ask a question related to your 5G network or infrastructure."
                    )
                    rc_txt = "Query blocked by 5G infrastructure domain guardrail (off-topic / non-infrastructure request)."

                diag = {
                    "incident_id": incident_id,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "llm_mode": "domain_guardrail",
                    "chat_answer": msg,
                    "root_cause": rc_txt,
                    "confidence": 1.0,
                    "severity": "NORMAL",
                    "suspected_component": "full-infra",
                    "rag_reference": "N/A",
                    "suggested_fix": "Ask a 5G Core or infrastructure question (e.g., 'Check 5G core health' or 'Why did SMF restart?').",
                    "recommended_action": {"action": "no_action", "target": "none", "requires_approval": False},
                    "evidence_summary": [f"Domain Guardrail ({verdict}): query='{user_query[:80]}'"],
                    "follow_ups": ["Check 5G core health", "Why did SMF restart?", "Review recent incidents"],
                }
                step_ev = {
                    "step": "triage",
                    "timestamp": diag["timestamp"],
                    "summary": f"Domain guardrail ({verdict}) — skipped LLM & telemetry tools for non-infrastructure query.",
                }
                if on_step:
                    try:
                        on_step(step_ev)
                    except Exception:
                        pass
                return {
                    "incident_id": incident_id,
                    "diagnosis": diag,
                    "triage": {"suspected_component": "full-infra", "alert_type": "DOMAIN_GUARDRAIL"},
                    "rag_references": [],
                    "steps": [step_ev],
                }

        self._step_callback = on_step
        try:
            initial_state: InvestigationState = {
                "incident_id": incident_id,
                "trigger_type": "alert" if alert else "query",
                "alert": alert or {},
                "user_query": user_query,
                "selected_node": selected_node or "",
                "chat_history": list(chat_history or []),
                "include_live_network": include_live_network,
                "steps_log": [],
            }
            final_state = self._graph.invoke(initial_state)
            return {
                "incident_id": incident_id,
                "diagnosis": final_state.get("diagnosis", {}),
                "triage": final_state.get("triage", {}),
                "rag_references": [
                    {"source": m["source"], "section": m["section"], "score": m["score"]}
                    for m in (final_state.get("rag_matches") or [])
                ],
                "steps": final_state.get("steps_log", []),
            }
        finally:
            self._step_callback = None


if __name__ == "__main__":
    brain = TelecomAIOpsBrain()
    fake_alert = {
        "alert_type": "SILENT_DEGRADATION_DETECTED",
        "risk_level": "CRITICAL",
        "anomaly_score": 0.98,
        "suspected_component": "niralos-upf-01",
        "reasons": [
            "UPF GTP-U packet drop spike (20.0%)",
            "High UPF data-plane latency (64.5 ms)",
        ],
        "snapshot": {
            "all_pods_running": True,
            "packet_drop_pct": 20.0,
            "upf_latency_ms": 64.5,
            "pfcp_associated": True,
        },
    }

    print("=== RUNNING 4-STEP LANGGRAPH AI BRAIN INVESTIGATION ===")
    result = brain.investigate(
        alert=fake_alert,
        include_live_network=False,
        on_step=lambda ev: print(f"  [STEP: {ev['step'].upper()}] {ev['summary']}"),
    )
    print("\n=== FINAL STRUCTURED DIAGNOSIS ===")
    print(json.dumps(result["diagnosis"], indent=2))
