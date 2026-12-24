# app/api.py

import os
import sys
import threading
from datetime import datetime
from fastapi import FastAPI, BackgroundTasks
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

from app.storage.db import Database
from app.config import Config
from app.parser.universal_parser import UniversalLogParser
from app.main import main as run_pipeline_main
from plugins.logs_plugin import tail_file_lines

app = FastAPI(title="5G Core Log AI Analytics Platform API", version="1.0.0")

# Enable CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

pipeline_running = False
parser = UniversalLogParser()


@app.get("/")
def read_root():
    static_index = os.path.join(os.path.dirname(__file__), "static", "index.html")
    if os.path.exists(static_index):
        return FileResponse(static_index)
    return JSONResponse({"status": "API active", "ui": "Place index.html in app/static"})


@app.get("/api/metrics/summary")
def get_metrics_summary():
    conn = None
    cursor = None
    try:
        conn = Database.get_connection()
        cursor = conn.cursor(dictionary=True)

        # Get latest feature record
        cursor.execute("SELECT * FROM features ORDER BY id DESC LIMIT 1")
        latest_feature = cursor.fetchone() or {}

        # Get latest prediction record
        cursor.execute("SELECT * FROM predictions ORDER BY id DESC LIMIT 1")
        latest_prediction = cursor.fetchone() or {}

        # Get latest file offset record
        cursor.execute("SELECT * FROM file_offsets WHERE file_name = %s LIMIT 1", (Config.LOG_PATH,))
        offset_row = cursor.fetchone() or {}

        # Get latest raw failure trace for root-cause diagnosis
        cursor.execute("SELECT raw_line FROM raw_failures ORDER BY id DESC LIMIT 5")
        raw_failures = cursor.fetchall() or []

        crash_location = "N/A"
        for rf in raw_failures:
            line_txt = rf.get("raw_line", "")
            if "[CRASH_SIGNATURE]" in line_txt or "../src/" in line_txt:
                parts = line_txt.split(" ")
                for p in parts:
                    if "../src/" in p or ".c:" in p or ".h:" in p:
                        crash_location = p.strip("()")
                        break

        risk_lvl = latest_prediction.get("risk_level", "NORMAL")
        anom_score = round(latest_prediction.get("anomaly_score", 0.0), 4)
        crashes = latest_feature.get("crash_detected", 0)

        file_size = 0
        if os.path.exists(Config.LOG_PATH):
            file_size = os.path.getsize(Config.LOG_PATH)

        last_pos = offset_row.get("last_position", 0)
        progress_pct = round((last_pos / file_size * 100), 2) if file_size > 0 else 100.0

        # Generate Predictive Diagnosis Message
        diagnosis = {
            "title": "System Operational & Healthy" if risk_lvl == "NORMAL" else "Critical 5G UPF C-Module Crash & Memory Corruption",
            "location": crash_location if crash_location != "N/A" else ("UPF GTP-U Path Subsystem" if crashes else "Normal"),
            "description": f"Segmentation fault / assertion failure triggered at {crash_location}. Log error rate reached {round(latest_feature.get('error_rate', 0.0) * 100, 1)}% with {latest_feature.get('unparsed_logs', 0)} binary corruption lines." if crashes else "No active crash signatures or binary corruption detected in the log stream.",
            "recommended_action": f"Inspect GTP-U buffer allocation in source file '{crash_location}' or restart container 'niral-upf-01'." if crashes else "System operating within nominal telemetry bounds."
        }

        return {
            "timestamp": datetime.now().isoformat(),
            "log_path": Config.LOG_PATH,
            "file_size_bytes": file_size,
            "processed_offset": last_pos,
            "progress_pct": min(progress_pct, 100.0),
            "pipeline_running": pipeline_running,
            "risk_level": risk_lvl,
            "anomaly_score": anom_score,
            "total_logs": latest_feature.get("total_logs", 0),
            "error_count": latest_feature.get("error_count", 0),
            "error_rate": round(latest_feature.get("error_rate", 0.0) * 100, 2),
            "log_rate": round(latest_feature.get("log_rate", 0.0), 2),
            "avg_log_interval_ms": round(latest_feature.get("avg_log_interval", 0.0) * 1000, 2),
            "unparsed_logs": latest_feature.get("unparsed_logs", 0),
            "crash_detected": crashes,
            "diagnosis": diagnosis
        }
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)
    finally:
        if cursor:
            try: cursor.close()
            except Exception: pass
        if conn:
            try: conn.close()
            except Exception: pass


@app.get("/api/metrics/history")
def get_metrics_history():
    conn = None
    cursor = None
    try:
        conn = Database.get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT * FROM features ORDER BY id DESC LIMIT 30")
        features_history = cursor.fetchall() or []
        features_history.reverse()

        cursor.execute("SELECT * FROM predictions ORDER BY id DESC LIMIT 30")
        predictions_history = cursor.fetchall() or []
        predictions_history.reverse()

        # Format datetimes for JSON serialization
        for item in features_history:
            if isinstance(item.get("timestamp"), datetime):
                item["timestamp"] = item["timestamp"].strftime("%H:%M:%S")

        for item in predictions_history:
            if isinstance(item.get("timestamp"), datetime):
                item["timestamp"] = item["timestamp"].strftime("%H:%M:%S")

        return {
            "features": features_history,
            "predictions": predictions_history
        }
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)
    finally:
        if cursor:
            try: cursor.close()
            except Exception: pass
        if conn:
            try: conn.close()
            except Exception: pass


@app.get("/api/failures/recent")
def get_recent_failures():
    conn = None
    cursor = None
    try:
        conn = Database.get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT * FROM raw_failures ORDER BY id DESC LIMIT 20")
        failures = cursor.fetchall() or []

        for f in failures:
            if isinstance(f.get("timestamp"), datetime):
                f["timestamp"] = f["timestamp"].strftime("%Y-%m-%d %H:%M:%S")

        return {"failures": failures}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)
    finally:
        if cursor:
            try: cursor.close()
            except Exception: pass
        if conn:
            try: conn.close()
            except Exception: pass


@app.get("/api/logs/recent")
def get_recent_logs(limit: int = 50):
    logs = []
    if not os.path.exists(Config.LOG_PATH):
        return {"logs": []}

    try:
        recent_lines = tail_file_lines(Config.LOG_PATH, num_lines=limit)

        for line in recent_lines:
            line_str = line.strip()
            if not line_str:
                continue
            parsed = parser.parse(line_str)
            if parsed:
                if isinstance(parsed.get("timestamp"), datetime):
                    parsed["timestamp"] = parsed["timestamp"].strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                logs.append(parsed)
            else:
                logs.append({
                    "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "system": "UNKNOWN",
                    "component": "FAILED",
                    "level": "UNPARSED",
                    "message": line_str,
                    "format": "UNPARSED"
                })

        logs.reverse()
        return {"logs": logs}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


def _execute_pipeline_bg():
    global pipeline_running
    pipeline_running = True
    try:
        run_pipeline_main()
    except Exception as e:
        print(f"⚠️ Pipeline execution background error: {e}")
    finally:
        pipeline_running = False


@app.post("/api/pipeline/run")
def trigger_pipeline():
    global pipeline_running
    if pipeline_running:
        return {"status": "running", "message": "Pipeline is already processing logs"}

    thread = threading.Thread(target=_execute_pipeline_bg, daemon=True)
    thread.start()
    return {"status": "started", "message": "Log streaming pipeline started in background"}


# Mount static directory
static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.api:app", host="0.0.0.0", port=8000, reload=True)
