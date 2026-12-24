# plugins/runtime_driver.py
"""
Component 1 — Runtime Driver Plugin (Docker & Kubernetes Auto-Detect).

Auto-detection order when runtime.mode == "auto":
  1. Kubernetes (in-cluster KUBERNETES_SERVICE_HOST or ~/.kube/config)
  2. Docker (local Docker daemon via docker.from_env())
  3. Mock fallback (if allow_mock_fallback is true, for local dev/demo without containers)

Exposes:
  - list_services(filter_5g: bool = False)
  - get_resource_stats(service_name: str)
  - restart_service(service_name: str)
  - get_service_logs(service_name: str, tail: int = 200)  # reused by Component 2 (logs_plugin)
"""

import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# Allow running directly via `python plugins/runtime_driver.py`
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.loader import load_config
from plugins.base import BasePlugin

try:
    import docker
    from docker.errors import DockerException, NotFound as DockerNotFound
except ImportError:
    docker = None
    DockerException = Exception
    DockerNotFound = Exception

try:
    from kubernetes import client as k8s_client, config as k8s_config
    from kubernetes.client.rest import ApiException as K8sApiException
except ImportError:
    k8s_client = None
    k8s_config = None
    K8sApiException = Exception


def _parse_k8s_cpu_to_pct(cpu_str: str) -> float:
    """Convert Kubernetes metrics-server CPU quantity (e.g. '125m', '50000000n') to % of 1 core."""
    if not cpu_str:
        return 0.0
    s = str(cpu_str).strip()
    try:
        if s.endswith("n"):
            return round(int(s[:-1]) / 1e7, 2)  # nanocores -> % of 1 core
        if s.endswith("u"):
            return round(int(s[:-1]) / 1e4, 2)  # microcores -> % of 1 core
        if s.endswith("m"):
            return round(int(s[:-1]) / 10.0, 2)  # millicores -> % of 1 core
        return round(float(s) * 100.0, 2)
    except ValueError:
        return 0.0


def _parse_k8s_mem_to_mb(mem_str: str) -> float:
    """Convert Kubernetes memory quantity (e.g. '256Mi', '1048576Ki') to MB."""
    if not mem_str:
        return 0.0
    s = str(mem_str).strip()
    multipliers = {
        "Ki": 1 / 1024,
        "Mi": 1.0,
        "Gi": 1024.0,
        "K": 1 / 1000,
        "M": 1.0,
        "G": 1000.0,
    }
    try:
        for suffix, factor in multipliers.items():
            if s.endswith(suffix):
                return round(float(s[: -len(suffix)]) * factor, 2)
        return round(float(s) / (1024 * 1024), 2)
    except ValueError:
        return 0.0


class RuntimeDriver(BasePlugin):
    name = "runtime_driver"
    description = "Auto-detects Docker or Kubernetes and inspects/restarts 5G Core containers/pods."
    version = "1.0.0"

    def __init__(self, runtime_cfg: Optional[Dict[str, Any]] = None):
        cfg = runtime_cfg if runtime_cfg is not None else load_config("config.yaml").get("runtime", {})
        self.configured_mode = str(cfg.get("mode", "auto")).lower()
        self.docker_host = cfg.get("docker_host") or os.getenv("DOCKER_HOST") or ""
        self.namespace = cfg.get("namespace", "default")
        self.service_filter = [s.lower() for s in cfg.get("service_filter", [])]
        self.allow_mock_fallback = bool(cfg.get("allow_mock_fallback", True))

        self.active_mode: str = "uninitialized"
        self.docker_client = None
        self.k8s_core_v1 = None
        self.k8s_custom_api = None
        self._init_error: Optional[str] = None

        self._detect_and_connect()

    # =========================================================================
    # AUTO-DETECTION & CONNECTION
    # =========================================================================

    def _detect_and_connect(self) -> None:
        if self.configured_mode == "mock":
            self.active_mode = "mock"
            return

        if self.configured_mode in ("auto", "k8s", "kubernetes"):
            if self._try_connect_k8s():
                self.active_mode = "k8s"
                return
            if self.configured_mode in ("k8s", "kubernetes"):
                if self.allow_mock_fallback:
                    self.active_mode = "mock"
                else:
                    self.active_mode = "unavailable"
                return

        if self.configured_mode in ("auto", "docker"):
            if self._try_connect_docker():
                self.active_mode = "docker"
                return

        if self.allow_mock_fallback:
            self.active_mode = "mock"
        else:
            self.active_mode = "unavailable"

    def _try_connect_k8s(self) -> bool:
        if k8s_client is None or k8s_config is None:
            self._init_error = "kubernetes Python SDK not installed"
            return False

        in_cluster = bool(os.getenv("KUBERNETES_SERVICE_HOST"))
        kubeconfig_path = Path(os.getenv("KUBECONFIG", str(Path.home() / ".kube" / "config")))

        if not in_cluster and not kubeconfig_path.exists():
            return False

        try:
            if in_cluster:
                k8s_config.load_incluster_config()
            else:
                k8s_config.load_kube_config(config_file=str(kubeconfig_path))

            core_v1 = k8s_client.CoreV1Api()
            # Lightweight connectivity check
            core_v1.list_namespaced_pod(namespace=self.namespace, limit=1, _request_timeout=3)
            self.k8s_core_v1 = core_v1
            self.k8s_custom_api = k8s_client.CustomObjectsApi()
            self._init_error = None
            return True
        except Exception as e:
            self._init_error = f"Kubernetes connection failed: {e}"
            return False

    def _try_connect_docker(self) -> bool:
        if docker is None:
            self._init_error = "docker Python SDK not installed"
            return False

        # Prefer configured remote Docker Engine API (e.g. tcp://192.168.2.7:2375), fallback to local env
        if self.docker_host:
            try:
                client = docker.DockerClient(base_url=self.docker_host, timeout=3)
                client.ping()
                self.docker_client = client
                self._init_error = None
                return True
            except Exception as e:
                self._init_error = f"Remote Docker ({self.docker_host}) failed: {e}"

        try:
            client = docker.from_env(timeout=3)
            client.ping()
            self.docker_client = client
            self._init_error = None
            return True
        except Exception as e:
            self._init_error = f"Docker connection failed: {e}"
            return False

    def _matches_filter(self, name: str) -> bool:
        if not self.service_filter:
            return True
        low = name.lower()
        return any(token in low for token in self.service_filter)

    # =========================================================================
    # BASE PLUGIN INTERFACE
    # =========================================================================

    def health_check(self) -> Dict[str, Any]:
        healthy = self.active_mode in ("k8s", "docker", "mock")
        details = f"Runtime active in '{self.active_mode}' mode."
        if self.active_mode == "mock" and self._init_error:
            details += f" (Fallback reason: {self._init_error})"
        elif not healthy and self._init_error:
            details = self._init_error

        return {
            "plugin": self.name,
            "healthy": healthy,
            "mode": self.active_mode,
            "namespace": self.namespace if self.active_mode == "k8s" else None,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "details": details,
        }

    def run(self, action: str = "list_services", **kwargs) -> Dict[str, Any]:
        if action == "list_services":
            return self.list_services(filter_5g=kwargs.get("filter_5g", False))
        if action == "get_resource_stats":
            return self.get_resource_stats(service_name=kwargs.get("service_name", ""))
        if action == "restart_service":
            return self.restart_service(service_name=kwargs.get("service_name", ""))
        if action == "get_service_logs":
            return self.get_service_logs(
                service_name=kwargs.get("service_name", ""),
                tail=int(kwargs.get("tail", 200)),
            )
        return self._envelope(
            status="error",
            mode=self.active_mode,
            error=f"Unsupported action '{action}'. Use list_services, get_resource_stats, restart_service, or get_service_logs.",
        )

    # =========================================================================
    # PUBLIC RUNTIME OPERATIONS
    # =========================================================================

    def list_services(self, filter_5g: bool = False, include_stats: bool = True) -> Dict[str, Any]:
        if self.active_mode == "k8s":
            return self._k8s_list_services(filter_5g)
        if self.active_mode == "docker":
            return self._docker_list_services(filter_5g, include_stats=include_stats)
        if self.active_mode == "mock":
            return self._mock_list_services(filter_5g)
        return self._envelope(status="error", mode=self.active_mode, error=self._init_error or "No runtime available")

    def get_resource_stats(self, service_name: str) -> Dict[str, Any]:
        if not service_name:
            return self._envelope(status="error", mode=self.active_mode, error="service_name is required")
        if self.active_mode == "k8s":
            return self._k8s_get_stats(service_name)
        if self.active_mode == "docker":
            return self._docker_get_stats(service_name)
        if self.active_mode == "mock":
            return self._mock_get_stats(service_name)
        return self._envelope(status="error", mode=self.active_mode, error=self._init_error or "No runtime available")

    def restart_service(self, service_name: str) -> Dict[str, Any]:
        if not service_name:
            return self._envelope(status="error", mode=self.active_mode, error="service_name is required")
        if self.active_mode == "k8s":
            return self._k8s_restart_service(service_name)
        if self.active_mode == "docker":
            return self._docker_restart_service(service_name)
        if self.active_mode == "mock":
            return self._mock_restart_service(service_name)
        return self._envelope(status="error", mode=self.active_mode, error=self._init_error or "No runtime available")

    def get_service_logs(self, service_name: str, tail: int = 200, since: Optional[int] = None, timestamps: bool = False) -> Dict[str, Any]:
        if not service_name:
            return self._envelope(status="error", mode=self.active_mode, error="service_name is required")
        if self.active_mode == "k8s":
            return self._k8s_get_logs(service_name, tail)
        if self.active_mode == "docker":
            return self._docker_get_logs(service_name, tail, since=since, timestamps=timestamps)
        if self.active_mode == "mock":
            return self._mock_get_logs(service_name, tail)
        return self._envelope(status="error", mode=self.active_mode, error=self._init_error or "No runtime available")

    # =========================================================================
    # KUBERNETES IMPLEMENTATION
    # =========================================================================

    def _k8s_list_services(self, filter_5g: bool) -> Dict[str, Any]:
        try:
            pods = self.k8s_core_v1.list_namespaced_pod(namespace=self.namespace).items
            metrics_map = self._k8s_fetch_all_pod_metrics()
            services: List[Dict[str, Any]] = []

            for pod in pods:
                name = pod.metadata.name
                if filter_5g and not self._matches_filter(name):
                    continue

                statuses = pod.status.container_statuses or []
                restarts = sum(cs.restart_count for cs in statuses)
                ready = all(cs.ready for cs in statuses) if statuses else False
                metric = metrics_map.get(name, {})

                services.append({
                    "name": name,
                    "runtime": "k8s",
                    "namespace": self.namespace,
                    "status": pod.status.phase or "Unknown",
                    "ready": ready,
                    "restarts": restarts,
                    "cpu_pct": metric.get("cpu_pct", 0.0),
                    "memory_mb": metric.get("memory_mb", 0.0),
                    "node": pod.spec.node_name,
                })

            return self._envelope(status="ok", mode="k8s", data={"count": len(services), "services": services})
        except Exception as e:
            return self._envelope(status="error", mode="k8s", error=str(e))

    def _k8s_fetch_all_pod_metrics(self) -> Dict[str, Dict[str, float]]:
        metrics: Dict[str, Dict[str, float]] = {}
        try:
            resp = self.k8s_custom_api.list_namespaced_custom_object(
                group="metrics.k8s.io",
                version="v1beta1",
                namespace=self.namespace,
                plural="pods",
            )
            for item in resp.get("items", []):
                pod_name = item.get("metadata", {}).get("name")
                cpu_total = 0.0
                mem_total = 0.0
                for c in item.get("containers", []):
                    usage = c.get("usage", {})
                    cpu_total += _parse_k8s_cpu_to_pct(usage.get("cpu", "0"))
                    mem_total += _parse_k8s_mem_to_mb(usage.get("memory", "0"))
                if pod_name:
                    metrics[pod_name] = {
                        "cpu_pct": round(cpu_total, 2),
                        "memory_mb": round(mem_total, 2),
                    }
        except Exception:
            # metrics-server may not be installed; return empty gracefully
            pass
        return metrics

    def _k8s_get_stats(self, service_name: str) -> Dict[str, Any]:
        try:
            pod = self.k8s_core_v1.read_namespaced_pod(name=service_name, namespace=self.namespace)
            metrics_map = self._k8s_fetch_all_pod_metrics()
            metric = metrics_map.get(service_name, {})
            statuses = pod.status.container_statuses or []
            return self._envelope(
                status="ok",
                mode="k8s",
                data={
                    "name": service_name,
                    "status": pod.status.phase,
                    "restarts": sum(cs.restart_count for cs in statuses),
                    "cpu_pct": metric.get("cpu_pct", 0.0),
                    "memory_mb": metric.get("memory_mb", 0.0),
                    "pod_ip": pod.status.pod_ip,
                },
            )
        except Exception as e:
            return self._envelope(status="error", mode="k8s", error=str(e))

    def _k8s_restart_service(self, service_name: str) -> Dict[str, Any]:
        try:
            # Deleting a pod managed by a Deployment/DaemonSet triggers a clean Kubernetes recreation
            self.k8s_core_v1.delete_namespaced_pod(name=service_name, namespace=self.namespace)
            return self._envelope(
                status="ok",
                mode="k8s",
                data={"service_name": service_name, "action": "pod_deleted_for_recreation"},
            )
        except Exception as e:
            return self._envelope(status="error", mode="k8s", error=str(e))

    def _k8s_get_logs(self, service_name: str, tail: int) -> Dict[str, Any]:
        try:
            raw_logs = self.k8s_core_v1.read_namespaced_pod_log(
                name=service_name,
                namespace=self.namespace,
                tail_lines=tail,
            )
            lines = raw_logs.splitlines()
            return self._envelope(
                status="ok",
                mode="k8s",
                data={"service_name": service_name, "line_count": len(lines), "lines": lines},
            )
        except Exception as e:
            return self._envelope(status="error", mode="k8s", error=str(e))

    # =========================================================================
    # DOCKER IMPLEMENTATION
    # =========================================================================

    def _calc_docker_stats(self, container) -> Dict[str, float]:
        """Exact official Docker CLI (`docker stats`) CPU% & Memory MiB/GiB formula (cgroup v1 & v2)."""
        try:
            stats = container.stats(stream=False)
            cpu_stats = stats.get("cpu_stats") or {}
            precpu_stats = stats.get("precpu_stats") or {}

            cpu_delta = (
                (cpu_stats.get("cpu_usage") or {}).get("total_usage", 0)
                - (precpu_stats.get("cpu_usage") or {}).get("total_usage", 0)
            )
            system_delta = (
                cpu_stats.get("system_cpu_usage", 0)
                - precpu_stats.get("system_cpu_usage", 0)
            )
            online_cpus = cpu_stats.get("online_cpus") or len(
                (cpu_stats.get("cpu_usage") or {}).get("percpu_usage") or [1]
            )
            cpu_pct = 0.0
            if system_delta > 0 and cpu_delta > 0:
                cpu_pct = round((cpu_delta / system_delta) * online_cpus * 100.0, 2)

            mem_stats = stats.get("memory_stats") or {}
            raw_usage = int(mem_stats.get("usage", 0) or 0)
            sub = mem_stats.get("stats") or {}
            # Official docker stats CLI cache subtraction:
            # cgroup v2 uses `inactive_file`; cgroup v1 uses `total_inactive_file` (fallback `cache`)
            if "inactive_file" in sub:
                cache_bytes = int(sub.get("inactive_file", 0) or 0)
            elif "total_inactive_file" in sub:
                cache_bytes = int(sub.get("total_inactive_file", 0) or 0)
            else:
                cache_bytes = int(sub.get("cache", 0) or 0)
            used_bytes = max(0, raw_usage - cache_bytes)
            mem_limit = int(mem_stats.get("limit", 0) or 0)

            mem_mb = round(used_bytes / (1024 * 1024), 2)
            mem_limit_gb = round(mem_limit / (1024 * 1024 * 1024), 2) if mem_limit else 0.0
            mem_pct = round((used_bytes / mem_limit) * 100.0, 2) if mem_limit else 0.0
            return {
                "cpu_pct": cpu_pct,
                "memory_mb": mem_mb,
                "memory_limit_gb": mem_limit_gb,
                "memory_pct": mem_pct,
            }
        except Exception:
            return {"cpu_pct": 0.0, "memory_mb": 0.0, "memory_limit_gb": 0.0, "memory_pct": 0.0}

    def _docker_list_services(self, filter_5g: bool, include_stats: bool = True) -> Dict[str, Any]:
        try:
            containers = self.docker_client.containers.list(all=True)
            services: List[Dict[str, Any]] = []

            for c in containers:
                if filter_5g and not self._matches_filter(c.name):
                    continue
                is_running = c.status == "running"
                res = (
                    self._calc_docker_stats(c)
                    if (is_running and include_stats)
                    else {"cpu_pct": 0.0, "memory_mb": 0.0, "memory_pct": 0.0}
                )
                attrs = c.attrs or {}
                state = attrs.get("State") or {}
                services.append({
                    "name": c.name,
                    "id": c.short_id,
                    "runtime": "docker",
                    "image": c.image.tags[0] if c.image.tags else c.image.short_id,
                    "status": c.status,
                    "ready": is_running,
                    "restart_count": int(attrs.get("RestartCount", 0) or 0),
                    "started_at": state.get("StartedAt", ""),
                    "oom_killed": bool(state.get("OOMKilled", False)),
                    "exit_code": int(state.get("ExitCode", 0) or 0),
                    "cpu_pct": res["cpu_pct"],
                    "memory_mb": res["memory_mb"],
                    "memory_pct": res["memory_pct"],
                })

            return self._envelope(status="ok", mode="docker", data={"count": len(services), "services": services})
        except Exception as e:
            return self._envelope(status="error", mode="docker", error=str(e))

    def fetch_all_resource_stats(self, filter_5g: bool = True) -> Dict[str, Dict[str, Any]]:
        """Fetch live CPU% & Memory MB for all running containers in parallel (~1.2s total)."""
        if self.active_mode != "docker" or not self.docker_client:
            return {}
        from concurrent.futures import ThreadPoolExecutor

        try:
            containers = self.docker_client.containers.list(all=False)
            targets = [c for c in containers if (not filter_5g or self._matches_filter(c.name))]
            out: Dict[str, Dict[str, Any]] = {}
            now_iso = datetime.now(timezone.utc).isoformat()

            def _probe(c):
                st = self._calc_docker_stats(c)
                st["updated_at"] = now_iso
                return c.name, st

            with ThreadPoolExecutor(max_workers=min(12, max(1, len(targets)))) as pool:
                for cname, st in pool.map(_probe, targets):
                    out[cname] = st
            return out
        except Exception:
            return {}

    def _resolve_docker_container(self, service_name: str):
        """Resolve exact name or fallback match (e.g. niralos-upf-01 -> niralos-upf-1)."""
        try:
            return self.docker_client.containers.get(service_name)
        except DockerNotFound:
            # Match by NF keyword (upf, amf, smf, nrf, sdn)
            norm = service_name.lower().replace("-0", "-")
            for c in self.docker_client.containers.list(all=True):
                if c.name.lower() == norm:
                    return c
            for token in ("upf", "amf", "smf", "nrf", "sdn", "nssf", "udm", "udr"):
                if token in norm:
                    for c in self.docker_client.containers.list(all=True):
                        if token in c.name.lower():
                            return c
            raise

    def _docker_get_stats(self, service_name: str) -> Dict[str, Any]:
        try:
            container = self._resolve_docker_container(service_name)
            res = self._calc_docker_stats(container) if container.status == "running" else {
                "cpu_pct": 0.0, "memory_mb": 0.0, "memory_pct": 0.0
            }
            return self._envelope(
                status="ok",
                mode="docker",
                data={
                    "name": container.name,
                    "id": container.short_id,
                    "status": container.status,
                    **res,
                },
            )
        except DockerNotFound:
            return self._envelope(status="error", mode="docker", error=f"Container '{service_name}' not found")
        except Exception as e:
            return self._envelope(status="error", mode="docker", error=str(e))

    def _docker_restart_service(self, service_name: str) -> Dict[str, Any]:
        try:
            container = self._resolve_docker_container(service_name)
            container.restart(timeout=10)
            return self._envelope(
                status="ok",
                mode="docker",
                data={"service_name": service_name, "action": "restarted", "new_status": container.status},
            )
        except DockerNotFound:
            return self._envelope(status="error", mode="docker", error=f"Container '{service_name}' not found")
        except Exception as e:
            return self._envelope(status="error", mode="docker", error=str(e))

    def _docker_get_logs(self, service_name: str, tail: int, since: Optional[int] = None, timestamps: bool = False) -> Dict[str, Any]:
        try:
            container = self._resolve_docker_container(service_name)
            if since is not None:
                raw = container.logs(since=int(since), tail=tail, timestamps=timestamps).decode("utf-8", errors="ignore")
            else:
                raw = container.logs(tail=tail, timestamps=timestamps).decode("utf-8", errors="ignore")
            lines = raw.splitlines()
            return self._envelope(
                status="ok",
                mode="docker",
                data={"service_name": service_name, "line_count": len(lines), "lines": lines},
            )
        except DockerNotFound:
            return self._envelope(status="error", mode="docker", error=f"Container '{service_name}' not found")
        except Exception as e:
            return self._envelope(status="error", mode="docker", error=str(e))

    # =========================================================================
    # MOCK / DEMO IMPLEMENTATION (Local Dev Fallback)
    # =========================================================================

    def _mock_services_catalog(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "niralos-upf-01",
                "runtime": "mock",
                "status": "Running",
                "ready": True,
                "restarts": 0,
                "cpu_pct": 38.4,
                "memory_mb": 412.6,
            },
            {
                "name": "niralos-smf-01",
                "runtime": "mock",
                "status": "Running",
                "ready": True,
                "restarts": 0,
                "cpu_pct": 14.2,
                "memory_mb": 218.5,
            },
            {
                "name": "niralos-amf-01",
                "runtime": "mock",
                "status": "Running",
                "ready": True,
                "restarts": 0,
                "cpu_pct": 19.7,
                "memory_mb": 264.0,
            },
            {
                "name": "niralos-sdn-01",
                "runtime": "mock",
                "status": "Running",
                "ready": True,
                "restarts": 0,
                "cpu_pct": 9.1,
                "memory_mb": 185.3,
            },
        ]

    def _mock_list_services(self, filter_5g: bool) -> Dict[str, Any]:
        services = self._mock_services_catalog()
        if filter_5g:
            services = [s for s in services if self._matches_filter(s["name"])]
        return self._envelope(status="ok", mode="mock", data={"count": len(services), "services": services})

    def _mock_get_stats(self, service_name: str) -> Dict[str, Any]:
        for svc in self._mock_services_catalog():
            if svc["name"] == service_name:
                return self._envelope(status="ok", mode="mock", data=svc)
        return self._envelope(status="error", mode="mock", error=f"Mock service '{service_name}' not found")

    def _mock_restart_service(self, service_name: str) -> Dict[str, Any]:
        return self._envelope(
            status="ok",
            mode="mock",
            data={
                "service_name": service_name,
                "action": "simulated_restart",
                "note": "Running in mock mode (no live Docker/K8s runtime detected).",
            },
        )

    def _mock_get_logs(self, service_name: str, tail: int) -> Dict[str, Any]:
        # Reuse existing local upf1.log sample if available for realistic mock output
        sample_log = PROJECT_ROOT / "app" / "upf1.log"
        lines: List[str] = []
        if sample_log.exists():
            with open(sample_log, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.read().splitlines()[-tail:]
        return self._envelope(
            status="ok",
            mode="mock",
            data={"service_name": service_name, "line_count": len(lines), "lines": lines},
        )


if __name__ == "__main__":
    import json

    driver = RuntimeDriver()
    print("=== HEALTH CHECK ===")
    print(json.dumps(driver.health_check(), indent=2))
    print("\n=== LIST SERVICES ===")
    services_resp = driver.list_services(filter_5g=True)
    print(json.dumps(services_resp, indent=2))

    services_list = (services_resp.get("data") or {}).get("services") or []
    if services_list:
        first_name = services_list[0]["name"]
        print(f"\n=== RESOURCE STATS ({first_name}) ===")
        print(json.dumps(driver.get_resource_stats(first_name), indent=2))
