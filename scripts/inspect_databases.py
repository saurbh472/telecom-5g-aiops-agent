# scripts/inspect_databases.py
"""
Safe, read-only database schema & collection inspector for 192.168.2.7.
Designed for multi-million-row tables: uses catalog metadata (pg_class.reltuples,
information_schema, estimated_document_count) and LIMIT 1 samples so it never
triggers a full table scan.
"""

import json
import sys
from datetime import datetime, date
from decimal import Decimal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.loader import load_config


def _json_default(obj):
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return float(obj)
    return str(obj)


def inspect_timescaledb(cfg: dict) -> dict:
    import psycopg2

    result = {"status": "ok", "database": cfg["database"], "host": cfg["host"], "hypertables": [], "tables": []}
    conn = None
    try:
        conn = psycopg2.connect(
            host=cfg["host"],
            port=cfg.get("port", 5432),
            user=cfg["user"],
            password=cfg["password"],
            dbname=cfg["database"],
            connect_timeout=cfg.get("connect_timeout", 5),
            options=f"-c statement_timeout={cfg.get('statement_timeout_ms', 5000)} -c default_transaction_read_only=on",
        )
        cur = conn.cursor()

        # 1. Hypertables metadata
        try:
            cur.execute("""
                SELECT hypertable_schema, hypertable_name, num_dimensions, num_chunks, compression_enabled
                FROM timescaledb_information.hypertables
                ORDER BY hypertable_name;
            """)
            for row in cur.fetchall():
                result["hypertables"].append({
                    "schema": row[0],
                    "name": row[1],
                    "dimensions": row[2],
                    "num_chunks": row[3],
                    "compression_enabled": row[4],
                })
        except Exception as e:
            result["hypertables_note"] = str(e)
            conn.rollback()

        # 2. All user tables + approximate row count (fast on millions of rows)
        cur.execute("""
            SELECT
                n.nspname AS schema_name,
                c.relname AS table_name,
                GREATEST(c.reltuples::bigint, 0) AS approx_rows,
                pg_size_pretty(pg_total_relation_size(c.oid)) AS total_size
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relkind IN ('r', 'p')
              AND n.nspname NOT IN ('pg_catalog', 'information_schema', '_timescaledb_internal', '_timescaledb_catalog', '_timescaledb_config', '_timescaledb_cache')
            ORDER BY pg_total_relation_size(c.oid) DESC;
        """)
        tables = cur.fetchall()

        for schema_name, table_name, approx_rows, total_size in tables:
            # Columns
            cur.execute("""
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = %s AND table_name = %s
                ORDER BY ordinal_position;
            """, (schema_name, table_name))
            cols = [{"name": r[0], "type": r[1]} for r in cur.fetchall()]

            # Indexes
            cur.execute("""
                SELECT indexname, indexdef
                FROM pg_indexes
                WHERE schemaname = %s AND tablename = %s;
            """, (schema_name, table_name))
            indexes = [{"name": r[0], "def": r[1]} for r in cur.fetchall()]

            # 1 fast sample row (no ORDER BY so no sort on millions of rows)
            sample = None
            try:
                cur.execute(f'SELECT * FROM "{schema_name}"."{table_name}" LIMIT 1;')
                row = cur.fetchone()
                if row:
                    col_names = [d[0] for d in cur.description]
                    sample = dict(zip(col_names, row))
            except Exception as e:
                sample = {"error": str(e)}
                conn.rollback()

            result["tables"].append({
                "schema": schema_name,
                "table": table_name,
                "approx_rows": approx_rows,
                "total_size": total_size,
                "columns": cols,
                "indexes": indexes,
                "sample_row": sample,
            })

        cur.close()
    except Exception as e:
        result["status"] = "error"
        result["error"] = str(e)
    finally:
        if conn:
            conn.close()
    return result


def inspect_mongodb(cfg: dict) -> dict:
    from pymongo import MongoClient

    result = {"status": "ok", "database": cfg["database"], "uri": cfg["uri"], "collections": []}
    client = None
    try:
        client = MongoClient(
            cfg["uri"],
            serverSelectionTimeoutMS=cfg.get("server_selection_timeout_ms", 5000),
            readPreference="secondaryPreferred",
        )
        client.admin.command("ping")
        db = client[cfg["database"]]
        coll_names = sorted(db.list_collection_names())

        for name in coll_names:
            coll = db[name]
            est_count = coll.estimated_document_count()
            indexes = list(coll.index_information().keys())
            sample = coll.find_one()
            sample_fields = {k: type(v).__name__ for k, v in sample.items()} if isinstance(sample, dict) else None
            result["collections"].append({
                "collection": name,
                "estimated_docs": est_count,
                "indexes": indexes,
                "sample_schema": sample_fields,
                "sample_doc": sample,
            })
    except Exception as e:
        result["status"] = "error"
        result["error"] = str(e)
    finally:
        if client:
            client.close()
    return result


def inspect_mysql(cfg: dict) -> dict:
    import mysql.connector

    result = {"status": "ok", "database": cfg["database"], "host": cfg["host"], "tables": []}
    conn = None
    try:
        conn = mysql.connector.connect(
            host=cfg["host"],
            port=cfg.get("port", 3306),
            user=cfg["user"],
            password=cfg.get("password", ""),
            database=cfg["database"],
            connection_timeout=5,
        )
        cur = conn.cursor(dictionary=True)
        cur.execute("""
            SELECT table_name, table_rows AS approx_rows,
                   ROUND((data_length + index_length) / 1024 / 1024, 2) AS size_mb
            FROM information_schema.tables
            WHERE table_schema = %s
            ORDER BY (data_length + index_length) DESC;
        """, (cfg["database"],))
        tables = cur.fetchall()

        for t in tables:
            tname = t["table_name"] if "table_name" in t else t["TABLE_NAME"]
            approx_rows = t.get("approx_rows") or t.get("TABLE_ROWS") or 0
            size_mb = t.get("size_mb") or 0

            cur.execute("""
                SELECT column_name, data_type, column_key
                FROM information_schema.columns
                WHERE table_schema = %s AND table_name = %s
                ORDER BY ordinal_position;
            """, (cfg["database"], tname))
            cols = cur.fetchall()

            sample = None
            try:
                cur.execute(f"SELECT * FROM `{tname}` LIMIT 1;")
                sample = cur.fetchone()
            except Exception as e:
                sample = {"error": str(e)}

            result["tables"].append({
                "table": tname,
                "approx_rows": approx_rows,
                "size_mb": size_mb,
                "columns": cols,
                "sample_row": sample,
            })
        cur.close()
    except Exception as e:
        result["status"] = "error"
        result["error"] = str(e)
    finally:
        if conn:
            conn.close()
    return result


if __name__ == "__main__":
    dbs = load_config("config.yaml").get("databases", {})
    report = {
        "timescaledb": inspect_timescaledb(dbs["timescaledb"]),
        "mongodb": inspect_mongodb(dbs["mongodb"]),
        "mysql_backend": inspect_mysql(dbs["mysql_backend"]),
        "mysql_analytics": inspect_mysql(dbs["mysql_analytics"]),
    }
    print(json.dumps(report, indent=2, default=_json_default))
