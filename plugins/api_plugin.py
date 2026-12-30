# plugins/api_plugin.py
"""
Component 4 — REST API Stats Plugin (httpx).

Polls NiralOS 5G Core REST APIs (SMF, AMF, UPF, NRF, NSSF) defined in config/apis.yaml.
- Strict per-endpoint timeout handling (never crashes; returns clean timeout/unreachable status)
- Supports path parameter formatting (e.g. {filename})
- Supports group-level polling (e.g. fetch_group("smf"), fetch_group("amf"))
- Caps large list/text responses so the AI Brain receives compact telemetry
"""

import sys
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.loader import load_config
from plugins.base import BasePlugin


def _compact_payload(payload: Any, max_items: int = 25, max_text_chars: int = 2000) -> Any:
    """Prevent giant API payloads from overflowing LLM context windows."""
    if isinstance(payload, list):
        if len(payload) > max_items:
            return {
                "total_items": len(payload),
                "truncated_to": max_items,
                "items": payload[:max_items],
            }
        return payload
    if isinstance(payload, str) and len(payload) > max_text_chars:
        return payload[-max_text_chars:]
    return payload


class APIStatsPlugin(BasePlugin):
    name = "api_plugin"
    description = "Polls NiralOS 5G Core REST API endpoints (SMF, AMF, UPF, NRF, NSSF) via httpx."
    version = "1.0.0"

    def __init__(self, apis_cfg: Optional[Dict[str, Any]] = None):
        cfg = apis_cfg if apis_cfg is not None else load_config("apis.yaml")
        self.defaults = cfg.get("defaults", {})
        self.default_timeout = float(self.defaults.get("timeout_seconds", 2.5))
        self.default_headers = dict(self.defaults.get("headers", {}))
        self.endpoints: Dict[str, Dict[str, Any]] = cfg.get("endpoints", {})
        self._lock = threading.Lock()
        self._nf_locks: Dict[str, threading.Lock] = {}
        self._nf_last_call: Dict[str, float] = {}
        self._nf_min_gap_s: float = float(self.defaults.get("min_gap_seconds", 0.5))
        self._cache: Dict[str, Any] = {}
        self._cache_ttl: float = float(self.defaults.get("cache_ttl_seconds", 30.0))
        self._error_cache_ttl: float = float(self.defaults.get("error_cache_ttl_seconds", 15.0))
        self.global_enabled: bool = True
        self.disabled_endpoints: Set[str] = set()
        self.call_log: deque = deque(maxlen=120)
        self.endpoint_stats: Dict[str, Dict[str, Any]] = {}

    # =========================================================================
    # DEVELOPER API CALL CONTROL & TELEMETRY
    # =========================================================================

    def is_endpoint_enabled(self, endpoint_name: str) -> bool:
        with self._lock:
            return self.global_enabled and (endpoint_name not in self.disabled_endpoints)

    def set_global_enabled(self, enabled: bool) -> None:
        with self._lock:
            self.global_enabled = bool(enabled)

    def set_endpoint_enabled(self, endpoint_name: str, enabled: bool) -> bool:
        if endpoint_name not in self.endpoints:
            return False
        with self._lock:
            if enabled:
                self.disabled_endpoints.discard(endpoint_name)
            else:
                self.disabled_endpoints.add(endpoint_name)
        return True

    def set_group_enabled(self, group_name: str, enabled: bool) -> int:
        grp = str(group_name or "").lower()
        count = 0
        with self._lock:
            for name, spec in self.endpoints.items():
                if str(spec.get("group", "")).lower() == grp:
                    if enabled:
                        self.disabled_endpoints.discard(name)
                    else:
                        self.disabled_endpoints.add(name)
                    count += 1
        return count

    def clear_call_log(self) -> None:
        with self._lock:
            self.call_log.clear()

    def _record_call(
        self,
        endpoint_name: str,
        group: str,
        method: str,
        url: str,
        status: str,
        http_status: Optional[int] = None,
        latency_ms: Optional[float] = None,
        error: Optional[str] = None,
        skipped: bool = False,
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        entry = {
            "ts": now_iso,
            "endpoint": endpoint_name,
            "group": group,
            "method": method,
            "url": url,
            "status": status,
            "http_status": http_status,
            "latency_ms": latency_ms,
            "error": (str(error)[:160] if error else None),
            "skipped": skipped,
        }
        with self._lock:
            self.call_log.append(entry)
            st = self.endpoint_stats.setdefault(endpoint_name, {
                "calls": 0,
                "ok_calls": 0,
                "error_calls": 0,
                "skipped_calls": 0,
                "last_status": None,
                "last_http_status": None,
                "last_latency_ms": None,
                "last_called": None,
                "last_error": None,
            })
            if skipped:
                st["skipped_calls"] += 1
            else:
                st["calls"] += 1
                if status == "ok":
                    st["ok_calls"] += 1
                else:
                    st["error_calls"] += 1
            st["last_status"] = status
            st["last_http_status"] = http_status
            st["last_latency_ms"] = latency_ms
            st["last_called"] = now_iso
            st["last_error"] = entry["error"]

    def get_developer_state(self, log_limit: int = 60) -> Dict[str, Any]:
        with self._lock:
            endpoints_list = []
            groups: Dict[str, Dict[str, int]] = {}
            for name, spec in sorted(self.endpoints.items()):
                grp = str(spec.get("group", "general")).lower()
                ep_enabled = name not in self.disabled_endpoints
                effective = self.global_enabled and ep_enabled
                st = dict(self.endpoint_stats.get(name) or {
                    "calls": 0,
                    "ok_calls": 0,
                    "error_calls": 0,
                    "skipped_calls": 0,
                    "last_status": "idle",
                    "last_http_status": None,
                    "last_latency_ms": None,
                    "last_called": None,
                    "last_error": None,
                })
                endpoints_list.append({
                    "name": name,
                    "group": grp,
                    "method": str(spec.get("method", "GET")).upper(),
                    "url": spec.get("url", ""),
                    "description": spec.get("description", ""),
                    "enabled": ep_enabled,
                    "effective_enabled": effective,
                    "requires_params": list(spec.get("requires_params") or []),
                    "stats": st,
                })
                g = groups.setdefault(grp, {"total": 0, "enabled": 0})
                g["total"] += 1
                if effective:
                    g["enabled"] += 1

            logs = list(self.call_log)[-log_limit:]
            logs.reverse()
            return {
                "global_enabled": self.global_enabled,
                "total_endpoints": len(endpoints_list),
                "enabled_count": sum(1 for e in endpoints_list if e["effective_enabled"]),
                "disabled_count": sum(1 for e in endpoints_list if not e["effective_enabled"]),
                "groups": groups,
                "endpoints": endpoints_list,
                "call_log": logs,
            }

    # =========================================================================
    # BASE PLUGIN INTERFACE
    # =========================================================================

    def health_check(self) -> Dict[str, Any]:
        # Probe one lightweight endpoint per primary group (SMF, AMF, UPF)
        probes = {
            "smf": "smf_pfcp_status",
            "amf": "amf_gnb_ue_total_count",
            "upf": "upf_if_combine_stat",
        }
        results: Dict[str, Any] = {}
        reachable_count = 0

        for grp, ep_name in probes.items():
            if ep_name not in self.endpoints:
                continue
            resp = self.fetch_api_stats(ep_name)
            ok = resp.get("status") == "ok"
            if ok:
                reachable_count += 1
            results[grp] = {
                "endpoint": ep_name,
                "url": self.endpoints[ep_name].get("url"),
                "status": resp.get("status"),
                "error": resp.get("error"),
            }

        return {
            "plugin": self.name,
            "healthy": reachable_count > 0,
            "mode": "live" if reachable_count > 0 else "degraded",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "details": f"{reachable_count}/{len(results)} core API groups reachable.",
            "probes": results,
            "total_configured_endpoints": len(self.endpoints),
        }

    def run(
        self,
        endpoint_name: Optional[str] = None,
        group: Optional[str] = None,
        path_params: Optional[Dict[str, Any]] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        if endpoint_name:
            return self.fetch_api_stats(endpoint_name=endpoint_name, path_params=path_params)
        if group:
            return self.fetch_group(group_name=group)
        return self._envelope(
            status="ok",
            mode="live",
            data={"endpoints": self.list_endpoints()},
        )

    # =========================================================================
    # PUBLIC API POLLING
    # =========================================================================

    def list_endpoints(self, group: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for name, spec in sorted(self.endpoints.items()):
            if group and spec.get("group") != group:
                continue
            out[name] = {
                "group": spec.get("group", "general"),
                "method": spec.get("method", "GET"),
                "url": spec.get("url", ""),
                "description": spec.get("description", ""),
            }
        return out

    def _get_nf_lock(self, group: str) -> threading.Lock:
        with self._lock:
            if group not in self._nf_locks:
                self._nf_locks[group] = threading.Lock()
            return self._nf_locks[group]

    def fetch_api_stats(
        self,
        endpoint_name: str,
        path_params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        bypass_disabled: bool = False,
    ) -> Dict[str, Any]:
        if endpoint_name not in self.endpoints:
            return self._envelope(
                status="error",
                mode="live",
                error=f"Unknown endpoint '{endpoint_name}'. Available: {sorted(self.endpoints.keys())}",
            )

        spec = self.endpoints[endpoint_name]
        url = spec.get("url", "")
        group = str(spec.get("group", "general")).lower()
        method = str(spec.get("method", "GET")).upper()
        timeout = float(spec.get("timeout_seconds", self.default_timeout))
        headers = {**self.default_headers, **(spec.get("headers") or {})}
        response_type = spec.get("response_type", "json")

        if not bypass_disabled and not self.is_endpoint_enabled(endpoint_name):
            self._record_call(
                endpoint_name=endpoint_name,
                group=group,
                method=method,
                url=url,
                status="disabled",
                latency_ms=0.0,
                error="Blocked by Developer API Control",
                skipped=True,
            )
            return self._envelope(
                status="disabled",
                mode="dev_disabled",
                data={
                    "endpoint": endpoint_name,
                    "group": group,
                    "url": url,
                    "disabled_by_dev": True,
                },
                error=f"Endpoint '{endpoint_name}' is disabled in Developer API Control.",
            )

        # Validate & substitute path params (e.g. {filename})
        required_params = spec.get("requires_params") or []
        if required_params:
            provided = path_params or {}
            missing = [p for p in required_params if p not in provided]
            if missing:
                return self._envelope(
                    status="error",
                    mode="live",
                    error=f"Endpoint '{endpoint_name}' requires path_params: {missing}",
                )
            url = url.format(**provided)

        use_cache = (method == "GET") and (not bypass_disabled) and (not path_params) and (json_body is None) and (self._cache_ttl > 0)
        nf_lock = self._get_nf_lock(group)
        with nf_lock:
            if use_cache:
                cached = self._cache.get(endpoint_name)
                if cached and (time.monotonic() - cached[0]) < cached[1]:
                    return cached[2]

            # Enforce minimum cooldown gap between ANY two calls to the same NF
            last_t = self._nf_last_call.get(group, 0.0)
            wait_s = self._nf_min_gap_s - (time.monotonic() - last_t)
            if wait_s > 0:
                time.sleep(wait_s)
            self._nf_last_call[group] = time.monotonic()

            t0 = time.perf_counter()
            try:
                with httpx.Client(timeout=timeout, headers=headers) as client:
                    resp = client.request(method, url, json=json_body)
                lat_ms = round(resp.elapsed.total_seconds() * 1000, 2)

                if resp.status_code >= 400:
                    err_msg = f"HTTP {resp.status_code}: {resp.text[:300]}"
                    self._record_call(endpoint_name, group, method, url, "http_error", resp.status_code, lat_ms, err_msg)
                    res = self._envelope(
                        status="http_error",
                        mode="live",
                        data={"endpoint": endpoint_name, "url": url, "http_status": resp.status_code},
                        error=err_msg,
                    )
                    if use_cache:
                        self._cache[endpoint_name] = (time.monotonic(), self._error_cache_ttl, res)
                    return res

                if response_type == "text":
                    lines = resp.text.splitlines()
                    payload: Any = {
                        "total_lines": len(lines),
                        "tail_lines": lines[-50:],
                    }
                else:
                    try:
                        raw_json = resp.json()
                        extract_fields = spec.get("extract_fields")
                        if extract_fields and isinstance(raw_json, dict):
                            payload = {k: raw_json.get(k) for k in extract_fields if k in raw_json}
                        else:
                            payload = _compact_payload(raw_json)
                    except ValueError:
                        payload = _compact_payload(resp.text)

                self._record_call(endpoint_name, group, method, url, "ok", resp.status_code, lat_ms)
                result = self._envelope(
                    status="ok",
                    mode="live",
                    data={
                        "endpoint": endpoint_name,
                        "group": group,
                        "url": url,
                        "http_status": resp.status_code,
                        "latency_ms": lat_ms,
                        "payload": payload,
                    },
                )
                if use_cache:
                    self._cache[endpoint_name] = (time.monotonic(), self._cache_ttl, result)
                return result
            except httpx.TimeoutException:
                lat_ms = round((time.perf_counter() - t0) * 1000, 2)
                err_msg = f"Request to '{url}' timed out after {timeout}s"
                self._record_call(endpoint_name, group, method, url, "timeout", None, lat_ms, err_msg)
                res = self._envelope(
                    status="timeout",
                    mode="live",
                    data={"endpoint": endpoint_name, "url": url, "timeout_seconds": timeout},
                    error=err_msg,
                )
                if use_cache:
                    self._cache[endpoint_name] = (time.monotonic(), self._error_cache_ttl, res)
                return res
            except httpx.ConnectError as e:
                lat_ms = round((time.perf_counter() - t0) * 1000, 2)
                err_msg = f"Connection failed for '{url}': {e}"
                self._record_call(endpoint_name, group, method, url, "unreachable", None, lat_ms, err_msg)
                res = self._envelope(
                    status="unreachable",
                    mode="live",
                    data={"endpoint": endpoint_name, "url": url},
                    error=err_msg,
                )
                if use_cache:
                    self._cache[endpoint_name] = (time.monotonic(), self._error_cache_ttl, res)
                return res
            except Exception as e:
                lat_ms = round((time.perf_counter() - t0) * 1000, 2)
                self._record_call(endpoint_name, group, method, url, "error", None, lat_ms, str(e))
                res = self._envelope(
                    status="error",
                    mode="live",
                    data={"endpoint": endpoint_name, "url": url},
                    error=str(e),
                )
                if use_cache:
                    self._cache[endpoint_name] = (time.monotonic(), self._error_cache_ttl, res)
                return res

    def fetch_group(self, group_name: str, skip_parameterized: bool = True) -> Dict[str, Any]:
        """Poll all non-parameterized GET endpoints belonging to a group (e.g. 'smf', 'amf', 'upf')."""
        results: Dict[str, Any] = {}
        ok_count = 0
        for name, spec in self.endpoints.items():
            if spec.get("group") != group_name:
                continue
            if skip_parameterized and spec.get("requires_params"):
                continue
            if spec.get("action_only"):
                continue
            res = self.fetch_api_stats(name)
            results[name] = {
                "status": res.get("status"),
                "latency_ms": (res.get("data") or {}).get("latency_ms"),
                "error": res.get("error"),
                "payload": (res.get("data") or {}).get("payload"),
            }
            if res.get("status") == "ok":
                ok_count += 1

        return self._envelope(
            status="ok" if ok_count > 0 else "degraded",
            mode="live",
            data={
                "group": group_name,
                "ok_count": ok_count,
                "total_polled": len(results),
                "results": results,
            },
        )


if __name__ == "__main__":
    import json

    plugin = APIStatsPlugin()
    print("=== API PLUGIN HEALTH ===")
    print(json.dumps(plugin.health_check(), indent=2))

    for grp in ("smf", "amf", "upf"):
        print(f"\n=== GROUP: {grp.upper()} ===")
        grp_res = plugin.fetch_group(grp)
        # Print compact summary per endpoint
        summary = {
            "group": grp,
            "ok_count": grp_res["data"]["ok_count"],
            "total_polled": grp_res["data"]["total_polled"],
            "endpoints": {
                k: {
                    "status": v["status"],
                    "latency_ms": v["latency_ms"],
                    "error": v["error"],
                    "payload_preview": str(v["payload"])[:160] if v["payload"] is not None else None,
                }
                for k, v in grp_res["data"]["results"].items()
            },
        }
        print(json.dumps(summary, indent=2))
