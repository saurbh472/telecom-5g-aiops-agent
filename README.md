# NIRAL 5G AI Telecom — AIOps Agent

An autonomous **AIOps monitoring, root-cause analysis, and operator-assisted remediation platform** built for 5G Core networks (such as NiralOS / Open5GS).

Traditional container orchestrators only check whether pods or containers are `Running`. In 5G networks, services frequently suffer from **silent degradation**—for example, a UPF pod staying green while silently dropping 20% of N3/N4/N6 packets, spiking latency, or losing PFCP associations. This platform continuously correlates multi-source telemetry, detects anomalies proactively, investigates incidents using a 4-step **LangGraph** AI workflow grounded in 3GPP runbooks via **RAG**, and recommends safe remediations behind explicit operator approval.

---

## UI Snapshots

### 3D 5G Core Topology — Overview (Dark Theme)
![Overview Dashboard - Dark Theme](docs/screenshots/telecom-overview-dark.png)

### 3D 5G Core Topology — Overview (Light Theme)
![Overview Dashboard - Light Theme](docs/screenshots/telecom-overview-light.png)

### Silent UPF Degradation Detection & AI Diagnosis (Operator Approval)
![Fault Simulation and AI Diagnosis](docs/screenshots/telecom-fault-investigation.png)

### Infrastructure & Database Health Monitoring
![Infrastructure and Database Health](docs/screenshots/telecom-infrastructure.png)

---

## Key Features

- **Silent Degradation Detection:** Continuous 30-second monitoring loop combining `scikit-learn` `IsolationForest` (with a pure-Python z-score fallback), a domain `RiskEngine`, and hard telecom KPI floors across 8 signals (`packet_drop_pct`, `upf_latency_ms`, `amf_latency_ms`, `error_rate`, `parse_error_rate`, `cpu_pct_max`, `critical_alarms`, `crash_detected`).
- **4-Step LangGraph Investigation Brain:** Structured `StateGraph` workflow that maps blast radius, gathers live evidence across 4 telemetry plugins, retrieves 3GPP cause codes and troubleshooting runbooks, and produces structured root-cause diagnoses and remediation plans.
- **Multi-Provider LLM Failover:** Works with OpenAI-compatible endpoints (Hermes Agent, NVIDIA Nemotron, Groq, Ollama, vLLM, OpenRouter) and Google Gemini native API, with automatic failover and a **deterministic rule-based fallback** when no API key is configured.
- **RAG Knowledge Base:** Persistent ChromaDB vector store (with automatic pure-Python BM25 fallback) performing section-aware Markdown chunking over `rag/docs/` (`3gpp_cause_codes.md`, `niralos_service_map.md`, `troubleshooting_runbooks.md`).
- **Plugin-Based Telemetry Architecture:**
  - `RuntimeDriver` — auto-detects Kubernetes, Docker, or local mock mode (when enabled).
  - `LogsPlugin` — ingests and parses UPF/core logs using `UniversalLogParser`.
  - `DBStatsPlugin` — read-only, time-bounded queries against TimescaleDB, MongoDB, and MySQL.
  - `APIStatsPlugin` — polls SMF, AMF, UPF, NRF, and NSSF REST endpoints.
  - `NetSecStubPlugin` — extension slot ready for Suricata IDS, Nmap, and Tshark integrations.
- **Operator-in-the-Loop Remediation:** Recommended actions (`restart_service`, `sdn_reroute`, `inspect_only`) require explicit operator approval via `/api/action/approve`.
- **Interactive Web Dashboard & Live Streaming:** FastAPI backend serving a built-in web UI (with 3D topology view via Three.js) and real-time `WS /ws/agent-stream` updates.
- **Built-in Demo & Benchmarking:** Deterministic fault injection (`POST /api/fault/inject`) and an evaluation suite (`benchmarks/evaluate_ai.py`) measuring classification metrics, RAG retrieval quality (`Hit@1`, `Recall@3`, `MRR`), triage accuracy, latency, and log-parser throughput.

---

## How It Works

```mermaid
flowchart LR
    subgraph Sources["5G Core Telemetry Sources"]
        R["Docker / Kubernetes<br/>(or Mock Fallback)"]
        L["Service Logs<br/>(UPF / Core)"]
        DB["TimescaleDB · MongoDB<br/>MySQL (Read-Only)"]
        API["SMF · AMF · UPF<br/>NRF · NSSF REST APIs"]
    end

    subgraph Plugins["Telemetry Plugins"]
        RP["RuntimeDriver"]
        LP["LogsPlugin"]
        DP["DBStatsPlugin"]
        AP["APIStatsPlugin"]
        NS["NetSecStubPlugin<br/>(Extension Slot)"]
    end

    subgraph Core["AI & Analytics Engine"]
        W["AnomalyWatcher<br/>(30s loop · IsolationForest)"]
        F["Forecaster &<br/>RiskEngine"]
        RAG["RAG Store<br/>(ChromaDB / BM25)"]
        B["LangGraph AI Brain<br/>(4-Step Workflow)"]
        LLM["LLM Providers<br/>(Hermes / NVIDIA / Gemini<br/>/ Rule Fallback)"]
    end

    subgraph UX["API & Operator Console"]
        FA["FastAPI + WebSocket<br/>(/ws/agent-stream)"]
        UI["Web Dashboard<br/>(3D Topology & Controls)"]
        OP["Operator Approval<br/>(/api/action/approve)"]
    end

    R --> RP
    L --> LP
    DB --> DP
    API --> AP

    RP & LP & DP & AP --> W
    W --> F
    W -->|"Alert / Anomaly"| B
    RP & LP & DP & AP --> B
    NS -.-> B
    RAG --> B
    LLM --> B
    B --> FA
    F --> FA
    FA <--> UI
    UI --> OP
    OP --> RP
```

### The 4-Step Investigation Workflow

Implemented strictly with LangGraph `StateGraph` in `brain/agent.py`:

1. **`triage`** — Parses the watcher alert or operator query and maps service dependencies and blast radius from `config/topology_map.yaml`.
2. **`investigate`** — Queries the 4 telemetry plugins (`RuntimeDriver`, `LogsPlugin`, `DBStatsPlugin`, `APIStatsPlugin`) to gather container health, recent errors, KPI metrics, and signaling status.
3. **`rag_lookup`** — Searches `rag/chroma_db` (or BM25 fallback) for relevant 3GPP cause codes, NiralOS service topology notes, and troubleshooting runbooks.
4. **`diagnose`** — Synthesizes a structured JSON diagnosis (root cause, confidence, evidence summary, and safe remediation plan) using the active LLM provider chain, or falls back deterministically if no LLM key is set or reachable.

Each step emits real-time events over `WS /ws/agent-stream` so operators can watch the investigation live in the dashboard.

---

## Project Structure

```text
telecom-5g-aiops-agent/
├── api/
│   ├── server.py              # FastAPI REST API, WebSocket streamer, and static UI host
│   └── static/                # Web dashboard assets (HTML/CSS/JS, 3D topology, vendored icons/fonts/Three.js)
├── app/
│   ├── main.py                # Standalone streaming log processing pipeline
│   ├── api.py                 # Analytics API module
│   ├── config.py              # Legacy/analytics env-based DB configuration
│   ├── classification/        # Failure classifier
│   ├── features/              # Feature engine & aggregations
│   ├── ingestion/             # Streaming log reader
│   ├── ml/                    # Anomaly detector, model utilities, prediction repository
│   ├── parser/                # Universal, base, and UPF log parsers
│   ├── risk/                  # Telecom risk scoring engine
│   ├── storage/               # MySQL repositories, schema manager, storage optimizer
│   └── static/                # Pipeline UI assets
├── benchmarks/
│   └── evaluate_ai.py         # AI/ML, RAG, parser, and triage benchmarking suite
├── brain/
│   └── agent.py               # 4-step LangGraph AI Brain & multi-provider LLM client
├── config/
│   ├── config.yaml            # Master platform configuration (${ENV_VAR:default} placeholders)
│   ├── apis.yaml              # SMF, AMF, UPF, NRF, NSSF REST endpoint definitions
│   ├── queries.yaml           # Read-only, time-bounded DB queries
│   ├── topology_map.yaml      # 5G Core service dependency & blast-radius graph
│   └── loader.py              # YAML loader with environment-variable interpolation
├── docs/
│   └── screenshots/           # UI snapshots displayed in README.md
├── plugins/
│   ├── base.py                # BasePlugin contract
│   ├── runtime_driver.py      # Kubernetes / Docker / mock auto-detect driver
│   ├── logs_plugin.py         # Log tailing & universal parsing plugin
│   ├── db_plugin.py           # TimescaleDB, MongoDB, and MySQL read-only plugin
│   ├── api_plugin.py          # 5G Core REST API polling plugin
│   └── netsec_stub.py         # Future NetSec plugin slot (Suricata / Nmap / Tshark)
├── rag/
│   ├── rag_store.py           # ChromaDB + BM25 fallback RAG store
│   └── docs/                  # Markdown 3GPP cause codes, service map, and runbooks
├── scripts/
│   ├── inspect_databases.py   # Safe, read-only DB schema & collection inspector
│   └── test_fault.py          # Fault-injection test helper
├── tests/                     # Phased pytest suite (test_phase1.py .. test_phase7.py)
├── watcher/
│   ├── anomaly_watcher.py     # 30-second multi-source anomaly detection loop
│   └── forecaster.py          # Forecasting, container stability & proactive insights
├── requirements.txt
└── .gitignore
```

---

## Installation & Setup

### Prerequisites

- **Python 3.12+** (tested on Python 3.12 / 3.13)
- **Git**
- Optional (for live cluster/telemetry integration):
  - Docker or Kubernetes (`~/.kube/config` or in-cluster)
  - Reachable NiralOS / Open5GS REST APIs and MySQL, TimescaleDB, or MongoDB instances
  - An API key for an LLM provider (or a local Ollama / vLLM / Hermes endpoint)

> **No 5G lab handy?** You can still install and run the platform immediately. With `allow_mock_fallback: true` (the default in `config/config.yaml`), the runtime driver falls back to mock 5G services, the RAG store runs locally, and the AI Brain uses its deterministic rule-based fallback if no LLM key is provided.

### 1. Clone the repository

```bash
git clone https://github.com/saurbh472/telecom-5g-aiops-agent.git
cd telecom-5g-aiops-agent
```

### 2. Create and activate a virtual environment

**Windows (PowerShell):**
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

**Linux / macOS (Bash):**
```bash
python3 -m venv venv
source venv/bin/activate
```

### 3. Install dependencies

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Configure environment variables

All secrets and environment-specific endpoints are read from OS environment variables using `${ENV_VAR:default}` interpolation in `config/config.yaml` and `config/apis.yaml`.

> **Important:** `config/loader.py` reads `os.getenv(...)` directly—it does **not** automatically load a `.env` file. Export variables in your shell (or process manager) before starting the server. Never commit API keys or `.env` files to Git.

| Variable | Description | Default in Config |
| :--- | :--- | :--- |
| `APP_ENV` | Application environment | `development` |
| `API_HOST` | Host interface for FastAPI server | `0.0.0.0` |
| `RUNTIME_MODE` | `auto`, `docker`, `k8s`, or `mock` | `auto` |
| `DOCKER_HOST` | Docker daemon URI | `tcp://192.168.2.7:2375` |
| `K8S_NAMESPACE` | Kubernetes namespace to inspect | `default` |
| `LOG_PATH` | Path to UPF/core log file | `app/upf.log` |
| `LLM_ACTIVE_PROVIDER` | `auto`, `hermes`, `nvidia`, `gemini`, or `rule` | `auto` |
| `LLM_BASE_URL` | Primary OpenAI-compatible base URL | `http://192.168.2.3:8642/v1` |
| `LLM_API_KEY` | API key for Hermes / primary LLM endpoint | *(empty — falls back to rule-based)* |
| `LLM_MODEL` | Model name for primary endpoint | `hermes-agent` |
| `NVIDIA_API_KEY` | API key for NVIDIA Nemotron endpoint | *(empty)* |
| `NVIDIA_MODEL` | NVIDIA model ID | `nvidia/nemotron-3.5-super-vl-120b-a12b` |
| `GEMINI_API_KEY` | API key for Google Gemini AI Studio | *(empty)* |
| `GEMINI_MODEL` | Gemini model ID | `gemini-3-flash-preview` |
| `DB_HOST` / `DB_USER` / `DB_PASSWORD` / `DB_NAME` | Analytics MySQL connection | `192.168.2.7` / `root` / *(empty)* / `network_ai` |
| `MYSQL_BACKEND_HOST` / `MYSQL_BACKEND_USER` / `MYSQL_BACKEND_PASSWORD` / `MYSQL_BACKEND_DB` | Backend MySQL (read-only) | `192.168.2.7` / `root` / *(empty)* / `backend_db` |
| `TIMESCALE_HOST` / `TIMESCALE_USER` / `TIMESCALE_PASSWORD` / `TIMESCALE_DB` | TimescaleDB (read-only) | `192.168.2.7` / `timescale_user` / *(override in prod)* / `timescale_db` |
| `MONGO_URI` / `MONGO_DB` | MongoDB (read-only) | `mongodb://192.168.2.7:27017/niralos` / `niralos` |
| `SMF_API_BASE` / `AMF_API_BASE` / `UPF_API_BASE` / `NRF_API_BASE` / `NSSF_API_BASE` | Override 5G Core REST API base URLs | See `config/apis.yaml` |

**Example — setting variables in PowerShell:**
```powershell
$env:RUNTIME_MODE = "mock"
$env:LLM_ACTIVE_PROVIDER = "auto"
$env:NVIDIA_API_KEY = "<your-nvidia-api-key>"
$env:GEMINI_API_KEY = "<your-gemini-api-key>"
```

**Example — setting variables in Bash:**
```bash
export RUNTIME_MODE=mock
export LLM_ACTIVE_PROVIDER=auto
export NVIDIA_API_KEY="<your-nvidia-api-key>"
export GEMINI_API_KEY="<your-gemini-api-key>"
```

*(You can also add or switch LLM providers at runtime from the UI via `Ctrl+Shift+M` or `POST /api/llm/config`—runtime updates stay in memory and are not written to disk.)*

### 5. Validate configuration

```bash
python config/loader.py
```

---

## Running the Platform

### Start the AIOps API & Web Dashboard

```bash
python api/server.py
```

Or with Uvicorn directly:

```bash
uvicorn api.server:app --host 0.0.0.0 --port 8000
```

Then open **http://localhost:8000** in your browser. Interactive API docs are available at **http://localhost:8000/docs**.

### Optional Utilities

- **Run the standalone streaming log pipeline** (requires MySQL configured via `DB_*` env vars):
  ```bash
  python -m app.main
  ```
- **Run the AI/ML & RAG benchmark suite:**
  ```bash
  python benchmarks/evaluate_ai.py
  ```
- **Inspect live database schemas safely (read-only, catalog-based):**
  ```bash
  python scripts/inspect_databases.py
  ```
- **Run the test suite:**
  ```bash
  pytest
  ```

---

## Key API & WebSocket Endpoints

| Method | Path | Description |
| :--- | :--- | :--- |
| `GET` | `/` | Built-in web dashboard |
| `GET` | `/api/status` | Live service health, 5G KPI evaluation, plugin status, latest diagnosis |
| `GET` | `/api/infra/live` | Live infrastructure telemetry snapshot |
| `GET` | `/api/plugins` | Registered telemetry plugins (including `netsec_plugin` stub) |
| `GET` | `/api/analytics/overview` | Aggregated analytics overview |
| `GET` | `/api/predictions/insights` | Forecasting & proactive stability insights |
| `POST` | `/api/investigate` | Trigger a 4-step LangGraph investigation (alert or operator query) |
| `POST` | `/api/fault/inject` | Inject a deterministic silent-degradation scenario (`upf_packet_drop`, `pfcp_drop`, `upf_crash`) |
| `POST` | `/api/action/approve` | Execute an operator-approved remediation (`restart_service`, `sdn_reroute`, `inspect_only`) |
| `GET` / `POST` | `/api/llm/config` | Inspect or switch active LLM provider / model at runtime |
| `GET` / `POST` | `/api/benchmarks` / `/api/benchmarks/run` | View or run AI/RAG benchmark evaluation |
| `GET` | `/api/notifications` | Alert & notification history (with evidence via `/api/notifications/{notif_id}/evidence`) |
| `WS` | `/ws/agent-stream` | Real-time stream of watcher alerts, LangGraph reasoning steps, and remediations |

---

## Security & Public Deployment Notes

- **No hardcoded API keys:** All LLM API keys (`LLM_API_KEY`, `NVIDIA_API_KEY`, `GEMINI_API_KEY`) are empty `${VAR:}` placeholders in `config/config.yaml`.
- **Ignored local files:** `.gitignore` excludes `venv/`, `__pycache__/`, `*.py[cod]`, `.pytest_cache/`, `.env`, `.env.*`, `*.log`, and generated vector indexes (`rag/chroma_db/`).
- **Read-only database posture:** Telemetry queries in `config/queries.yaml` and `scripts/inspect_databases.py` are read-only and time-bounded (with PostgreSQL `statement_timeout` and `default_transaction_read_only=on`).
- **Before deploying outside a local lab:**
  - Override default RFC1918 lab addresses (`192.168.2.x`, `127.101.202.x`) and placeholder DB credentials (such as `TIMESCALE_PASSWORD`) via environment variables.
  - Restrict `API_HOST`, CORS, and place the server behind authentication/TLS before exposing it on an untrusted network.
  - If any API key was ever used locally inside config files prior to clearing them, rotate it in the provider console.

---

## Extensibility

- **Add a new LLM provider:** Uncomment or add an entry under `llm.providers` in `config/config.yaml` (supporting `openai_compatible` or `gemini_native`), or add one live via the dashboard switcher (`POST /api/llm/config`).
- **Add NetSec / packet-inspection tools:** Implement `suricata_alerts`, `nmap_scan`, or `tshark_capture` inside `plugins/netsec_stub.py` following the `BasePlugin` contract.
- **Expand RAG runbooks:** Add Markdown files to `rag/docs/` with `##` / `###` section headings; `RAGStore` automatically chunks and indexes them.
