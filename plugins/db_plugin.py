# plugins/db_plugin.py
"""
Component 3 — Database Stats Plugin (TimescaleDB, MongoDB, MySQL).

Reads named, scale-safe telemetry queries from config/queries.yaml and executes them
in strict READ-ONLY mode against:
  - TimescaleDB (192.168.2.7:5432 / timescale_db) — chunk-pruned hypertable queries
  - MongoDB     (192.168.2.7:27017 / niralos)     — estimated counts & projected finds
  - MySQL       (192.168.2.7:3306 / backend_db & network_ai)

Designed for multi-million-row tables:
  - Enforces read-only SQL guard (SELECT / WITH only)
  - Enforces statement_timeout on TimescaleDB/PostgreSQL
  - Caps returned rows to max_rows (default 50) for compact LLM & API responses
"""

import re
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.loader import load_config
from plugins.base import BasePlugin

FORBIDDEN_SQL_PATTERN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|COPY)\b",
    re.IGNORECASE,
)


def _sanitize_value(val: Any) -> Any:
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, bytes):
        return val.decode("utf-8", errors="ignore")
    if isinstance(val, dict):
        return {str(k): _sanitize_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_sanitize_value(v) for v in val]
    if type(val).__name__ == "ObjectId":
        return str(val)
    return val


def _assert_read_only_sql(sql: str) -> None:
    stripped = sql.strip()
    upper = stripped.upper()
    if not (upper.startswith("SELECT") or upper.startswith("WITH")):
        raise ValueError("Only read-only SELECT / WITH queries are permitted.")
    if FORBIDDEN_SQL_PATTERN.search(stripped):
        raise ValueError("Query contains forbidden write/DDL keywords.")


class DBStatsPlugin(BasePlugin):
    name = "db_plugin"
    description = "Executes named read-only telemetry queries against TimescaleDB, MongoDB, and MySQL."
    version = "1.0.0"

    def __init__(
        self,
        db_cfg: Optional[Dict[str, Any]] = None,
        queries_cfg: Optional[Dict[str, Any]] = None,
    ):
        self.db_cfg = db_cfg if db_cfg is not None else load_config("config.yaml").get("databases", {})
        self.queries_cfg = queries_cfg if queries_cfg is not None else load_config("queries.yaml")
        self._metric_index: Dict[str, Tuple[str, Dict[str, Any]]] = self._build_metric_index()

    def _build_metric_index(self) -> Dict[str, Tuple[str, Dict[str, Any]]]:
        index: Dict[str, Tuple[str, Dict[str, Any]]] = {}
        for db_key, metrics in (self.queries_cfg or {}).items():
            if not isinstance(metrics, dict):
                continue
            for metric_name, spec in metrics.items():
                index[metric_name] = (db_key, spec)
        return index

    # =========================================================================
    # BASE PLUGIN INTERFACE
    # =========================================================================

    def health_check(self) -> Dict[str, Any]:
        checks: Dict[str, Any] = {}
        any_healthy = False

        # 1. TimescaleDB
        if self.db_cfg.get("timescaledb", {}).get("enabled", True):
            checks["timescaledb"] = self._ping_timescaledb(self.db_cfg["timescaledb"])
            any_healthy = any_healthy or checks["timescaledb"]["healthy"]

        # 2. MongoDB
        if self.db_cfg.get("mongodb", {}).get("enabled", True):
            checks["mongodb"] = self._ping_mongodb(self.db_cfg["mongodb"])
            any_healthy = any_healthy or checks["mongodb"]["healthy"]

        # 3. MySQL Backend & Analytics
        for key in ("mysql_backend", "mysql_analytics"):
            if self.db_cfg.get(key, {}).get("enabled", True):
                checks[key] = self._ping_mysql(self.db_cfg[key])
                any_healthy = any_healthy or checks[key]["healthy"]

        return {
            "plugin": self.name,
            "healthy": any_healthy,
            "mode": "live" if any_healthy else "degraded",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "details": f"{sum(1 for c in checks.values() if c['healthy'])}/{len(checks)} databases reachable.",
            "databases": checks,
            "available_metrics": sorted(self._metric_index.keys()),
        }

    def run(self, metric_name: Optional[str] = None, max_rows: int = 50, **kwargs) -> Dict[str, Any]:
        if not metric_name:
            return self._envelope(
                status="ok",
                mode="live",
                data={"available_metrics": self.list_metrics()},
            )
        return self.run_db_metric(metric_name=metric_name, max_rows=int(max_rows))

    # =========================================================================
    # PUBLIC METRIC EXECUTION
    # =========================================================================

    def list_metrics(self) -> Dict[str, Dict[str, str]]:
        return {
            name: {
                "database": db_key,
                "description": spec.get("description", ""),
            }
            for name, (db_key, spec) in sorted(self._metric_index.items())
        }

    def run_db_metric(self, metric_name: str, max_rows: int = 50) -> Dict[str, Any]:
        if metric_name not in self._metric_index:
            return self._envelope(
                status="error",
                mode="live",
                error=f"Unknown metric '{metric_name}'. Available: {sorted(self._metric_index.keys())}",
            )

        db_key, spec = self._metric_index[metric_name]
        cfg = self.db_cfg.get(db_key)
        if not cfg or not cfg.get("enabled", True):
            return self._envelope(
                status="error",
                mode="live",
                error=f"Database '{db_key}' is disabled or missing in config.yaml.",
            )

        try:
            if db_key == "timescaledb":
                rows = self._exec_timescaledb(cfg, spec["sql"], max_rows=max_rows)
            elif db_key == "mongodb":
                rows = self._exec_mongodb(cfg, spec, max_rows=max_rows)
            elif db_key.startswith("mysql"):
                rows = self._exec_mysql(cfg, spec["sql"], max_rows=max_rows)
            else:
                return self._envelope(status="error", mode="live", error=f"Unsupported database key '{db_key}'")

            return self._envelope(
                status="ok",
                mode="live",
                data={
                    "metric": metric_name,
                    "database": db_key,
                    "description": spec.get("description", ""),
                    "row_count": len(rows) if isinstance(rows, list) else 1,
                    "rows": rows,
                },
            )
        except Exception as e:
            return self._envelope(
                status="error",
                mode="live",
                error=f"[{db_key}:{metric_name}] {e}",
            )

    # =========================================================================
    # ENGINE-SPECIFIC READ-ONLY EXECUTORS
    # =========================================================================

    def _exec_timescaledb(self, cfg: Dict[str, Any], sql: str, max_rows: int) -> List[Dict[str, Any]]:
        import psycopg2

        _assert_read_only_sql(sql)
        conn = None
        try:
            timeout_ms = int(cfg.get("statement_timeout_ms", 5000))
            conn = psycopg2.connect(
                host=cfg["host"],
                port=int(cfg.get("port", 5432)),
                user=cfg["user"],
                password=cfg["password"],
                dbname=cfg["database"],
                connect_timeout=int(cfg.get("connect_timeout", 5)),
                options=f"-c statement_timeout={timeout_ms} -c default_transaction_read_only=on",
            )
            cur = conn.cursor()
            cur.execute(sql)
            cols = [desc[0] for desc in cur.description]
            raw_rows = cur.fetchmany(max_rows)
            cur.close()
            return [{col: _sanitize_value(val) for col, val in zip(cols, row)} for row in raw_rows]
        finally:
            if conn:
                conn.close()

    def _exec_mongodb(self, cfg: Dict[str, Any], spec: Dict[str, Any], max_rows: int) -> Any:
        from pymongo import MongoClient

        client = None
        try:
            client = MongoClient(
                cfg["uri"],
                serverSelectionTimeoutMS=int(cfg.get("server_selection_timeout_ms", 5000)),
                readPreference="secondaryPreferred",
            )
            db = client[cfg["database"]]
            coll = db[spec["collection"]]
            op = spec.get("operation", "find")

            if op == "estimated_count":
                return [{"collection": spec["collection"], "estimated_count": coll.estimated_document_count()}]

            if op == "count":
                return [{"collection": spec["collection"], "count": coll.count_documents(spec.get("filter", {}))}]

            if op == "find":
                cursor = coll.find(spec.get("filter", {}), spec.get("projection"))
                if spec.get("sort"):
                    cursor = cursor.sort(spec["sort"])
                limit = min(int(spec.get("limit", max_rows)), max_rows)
                docs = list(cursor.limit(limit))
                return [_sanitize_value(doc) for doc in docs]

            raise ValueError(f"Unsupported MongoDB operation '{op}'")
        finally:
            if client:
                client.close()

    def _exec_mysql(self, cfg: Dict[str, Any], sql: str, max_rows: int) -> List[Dict[str, Any]]:
        import mysql.connector

        _assert_read_only_sql(sql)
        conn = None
        try:
            conn = mysql.connector.connect(
                host=cfg["host"],
                port=int(cfg.get("port", 3306)),
                user=cfg["user"],
                password=cfg.get("password", ""),
                database=cfg["database"],
                connection_timeout=5,
            )
            cur = conn.cursor(dictionary=True)
            cur.execute(sql)
            raw_rows = cur.fetchmany(max_rows)
            # Drain remaining rows if any to keep connector clean
            try:
                cur.fetchall()
            except Exception:
                pass
            cur.close()
            return [_sanitize_value(row) for row in raw_rows]
        finally:
            if conn:
                conn.close()

    # =========================================================================
    # HEALTH PINGS
    # =========================================================================

    def _ping_timescaledb(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        import psycopg2

        conn = None
        try:
            conn = psycopg2.connect(
                host=cfg["host"],
                port=int(cfg.get("port", 5432)),
                user=cfg["user"],
                password=cfg["password"],
                dbname=cfg["database"],
                connect_timeout=int(cfg.get("connect_timeout", 5)),
            )
            cur = conn.cursor()
            cur.execute("SELECT 1;")
            cur.fetchone()
            cur.close()
            return {"healthy": True, "host": cfg["host"], "database": cfg["database"]}
        except Exception as e:
            return {"healthy": False, "host": cfg["host"], "database": cfg["database"], "error": str(e)}
        finally:
            if conn:
                conn.close()

    def _ping_mongodb(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        from pymongo import MongoClient

        client = None
        try:
            client = MongoClient(
                cfg["uri"],
                serverSelectionTimeoutMS=int(cfg.get("server_selection_timeout_ms", 5000)),
            )
            client.admin.command("ping")
            return {"healthy": True, "database": cfg["database"]}
        except Exception as e:
            return {"healthy": False, "database": cfg["database"], "error": str(e)}
        finally:
            if client:
                client.close()

    def _ping_mysql(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        import mysql.connector

        conn = None
        try:
            conn = mysql.connector.connect(
                host=cfg["host"],
                port=int(cfg.get("port", 3306)),
                user=cfg["user"],
                password=cfg.get("password", ""),
                database=cfg["database"],
                connection_timeout=5,
            )
            return {"healthy": True, "host": cfg["host"], "database": cfg["database"]}
        except Exception as e:
            return {"healthy": False, "host": cfg["host"], "database": cfg["database"], "error": str(e)}
        finally:
            if conn:
                conn.close()


if __name__ == "__main__":
    import json

    plugin = DBStatsPlugin()
    print("=== DB PLUGIN HEALTH ===")
    print(json.dumps(plugin.health_check(), indent=2))

    for sample_metric in ("nf_status_overview", "recent_alarms", "subscriber_summary", "slice_configurations", "n3_n4_n6_interface_health", "upf_latency_health"):
        print(f"\n=== METRIC: {sample_metric} ===")
        print(json.dumps(plugin.run_db_metric(sample_metric, max_rows=5), indent=2))
