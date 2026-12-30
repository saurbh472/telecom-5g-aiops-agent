# NIRAL 5G AI Telecom — AIOps Agent

An autonomous **AIOps monitoring, root-cause analysis, and operator-assisted remediation platform** built for 5G Core networks (such as NiralOS / Open5GS).

Traditional container orchestrators only check whether pods or containers are `Running`. In 5G networks, services frequently suffer from **silent degradation**—for example, a UPF pod staying green while silently dropping 20% of N3/N4/N6 packets, spiking latency, or losing PFCP associations. This platform brings together multi-source telemetry, anomaly-scoring components, and a 4-step **LangGraph** investigation workflow grounded in 3GPP runbooks via **RAG**. It returns evidence-based diagnoses and recommends safe remediations behind explicit operator approval; see the watcher note below for the current background-loop startup behavior.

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

- **Silent Degradation Detection:** `AnomalyWatcher` combines `scikit-learn` `IsolationForest` (with a pure-Python z-score fallback), a domain `RiskEngine`, and telecom KPI floors across 8 signals (`packet_drop_pct`, `upf_latency_ms`, `amf_latency_ms`, `error_rate`, `parse_error_rate`, `cpu_pct_max`, `critical_alarms`, `crash_detected`). The watcher implements a configurable 30-second loop; see the runtime note below for what the standard API startup currently enables.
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
        DB["TimescaleDB · MongoDB<br/>MySQL telemetry / analytics"]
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
    W -->|"Watcher alert event"| FA
    RP & LP & DP & AP --> B
    NS -.-> B
    RAG --> B
    LLM --> B
    FA -->|"Explicit investigation request"| B
    B --> FA
    F --> FA
    FA <--> UI
    UI --> OP
    OP --> RP
```

### The 4-Step Investigation Workflow

Implemented strictly with LangGraph `StateGraph` in `brain/agent.py`:

1. **`triage`** — Parses an alert supplied to an investigation or an operator query and maps service dependencies and blast radius from `config/topology_map.yaml`.
2. **`investigate`** — Gathers runtime and log evidence, and queries `DBStatsPlugin` and `APIStatsPlugin` only when `include_live_network=true`.
3. **`rag_lookup`** — Searches `rag/chroma_db` (or BM25 fallback) for relevant 3GPP cause codes, NiralOS service topology notes, and troubleshooting runbooks.
4. **`diagnose`** — Synthesizes a structured JSON diagnosis (root cause, confidence, evidence summary, and safe remediation plan) using the active LLM provider chain, or falls back deterministically if no LLM key is set or reachable.

Each step emits real-time events over `WS /ws/agent-stream` so operators can watch the investigation live in the dashboard.

### Code map: what each part does

| Code | Responsibility | How it connects |
| :--- | :--- | :--- |
| `api/server.py` | Composition root: constructs shared services, hosts the web UI, REST routes, and WebSocket endpoint. | Passes the same plugin and RAG instances to the brain and watcher. |
| `api/static/` | Client and Developer dashboards, 3D topology, UI behavior, and styles. | Calls FastAPI over HTTP and listens for updates on `/ws/agent-stream`; it does not call Hermes or databases directly. |
| `plugins/runtime_driver.py` | Reads container/pod state and resource data using Docker, Kubernetes, or mock mode. | Used by the API, logs plugin, watcher, and AI investigation. |
| `plugins/logs_plugin.py` | Reads runtime or configured file logs and parses them into normalized events. | Uses `RuntimeDriver` for container logs and parser code in `app/parser/` for log formats. |
| `plugins/db_plugin.py` | Runs named telemetry queries and health checks against MySQL, TimescaleDB, and MongoDB. | Uses connection/query definitions from `config/config.yaml` and `config/queries.yaml`. |
| `plugins/api_plugin.py` | Calls 5G NF REST endpoints such as SMF, AMF, and UPF. | Endpoint URLs come from `config/apis.yaml`; NF calls have per-NF locking and caching. |
| `plugins/netsec_stub.py` | Placeholder extension point, not a functioning IDS/scanner integration. | Advertised in the plugin registry; no security products need to be installed for it. |
| `watcher/anomaly_watcher.py`, `watcher/forecaster.py` | Normalize KPIs, score risk/anomalies, and produce forecasts/insights. | Uses runtime, logs, database, and NF API plugins. |
| `brain/agent.py` | Runs the four LangGraph steps and formats the diagnosis/action recommendation. | Receives evidence from plugins, runbook matches from RAG, and optionally calls an LLM provider. |
| `rag/rag_store.py`, `rag/docs/` | Chunks local Markdown runbooks, indexes them, and retrieves relevant passages. | Passages are included in the diagnosis prompt; RAG can fall back to local lexical ranking. |
| `config/` | YAML configuration for integrations, queries, topology, and environment-variable overrides. | Loaded by the API and plugin constructors at startup. |
| `app/` | Shared log parsers, feature extraction, ML/risk code, and MySQL repositories. | The main API reuses these modules for parsing and telemetry persistence. |
| `app/main.py`, `app/api.py` | Optional standalone log-ingestion pipeline and its separate analytics API/UI. | Neither is started by the current Compose service; `app/api.py` also defaults to port 8000, so don't start both API entrypoints on the same host port. |
| `tests/` | Phase-based unit and API workflow tests. | Validates plugins, investigation paths, telemetry safety, and approval flows. |

There are **two different FastAPI entrypoints** in the repository: `api/server.py` is the primary AIOps dashboard/API used by Docker Compose; `app/api.py` is the separate log analytics API associated with the optional ingestion pipeline.

### What happens at runtime

1. **Startup:** `api/server.py` loads YAML configuration, creates the plugins, initializes the RAG store from `rag/docs/`, builds the LangGraph brain, and constructs the watcher.
2. **Dashboard:** FastAPI serves `api/static/index.html` (and the Developer view). The browser requests status, infrastructure, analytics, and incident data from REST routes and connects to the WebSocket for investigation/action events.
3. **Live overview:** The browser refreshes infrastructure and notifications about every three seconds. `/api/infra/live` assembles telemetry; independent database/runtime work can run in parallel, while its embedded NF REST calls are issued sequentially. The API plugin also applies caching and per-NF request locking.
4. **Investigation:** `/api/investigate` or a dashboard action runs triage → evidence collection → RAG search → diagnosis. Each completed step can be streamed to the browser. With `include_live_network=false`, the investigation still reads runtime/log evidence but skips its database and NF REST queries.
5. **Recommendation and action:** The diagnosis is advisory. A proposed remediation is registered as a pending approval; it is not supposed to execute until `/api/action/approve` is called by an operator. The runtime plugin performs the approved action and the API records an in-memory audit entry.

> **Current watcher behavior:** `AnomalyWatcher` has a configurable 30-second background loop and the FastAPI lifespan stops it on shutdown, but the lifespan currently does not call `start_background()`. `/api/status` performs an on-demand evaluation when there is no cached evaluation (`live_network` defaults to false), and fault-injection routes can evaluate synthetic events. If the watcher is started, its callback broadcasts an alert event; it does not automatically launch the four-step brain investigation. The dashboard's three-second overview refresh is a separate telemetry refresh; it does not itself start the 30-second watcher. The `auto_trigger_brain` config value is currently not wired into this flow. If continuous autonomous alerts and investigations are a deployment requirement, explicitly wire and validate those behaviors before relying on them.

### Hermes, LLM providers, and RAG: what must be installed?

**Hermes is optional and is not installed in this repository's application container.** It is an inference server that can run on one separate GPU/server host and expose an OpenAI-compatible HTTP endpoint. The AIOps service sends compact telemetry and retrieved runbook text to that endpoint; the browser never connects to Hermes directly. One reachable Hermes endpoint can serve multiple AIOps instances, subject to its capacity and the app's credentials/network policy.

| Choice | What runs where | What to configure |
| :--- | :--- | :--- |
| Hermes on-prem | Hermes and its chosen model run once on a reachable inference host; this AIOps app remains a separate service. | `LLM_ACTIVE_PROVIDER=hermes`, `LLM_BASE_URL=http://<reachable-hermes-host>:<port>/v1`, `LLM_MODEL=<model-served-by-hermes>`, and a non-empty `LLM_API_KEY` accepted by that endpoint. |
| NVIDIA/Gemini hosted API | No Hermes server is required; the provider serves the model. | Select `nvidia` or `gemini`/`auto` and provide the matching provider key/model settings. The container needs outbound network access. |
| Rule-based mode | No model server, GPU, or LLM key. | `LLM_ACTIVE_PROVIDER=rule`; diagnosis uses the repository's deterministic evidence-based fallback. |

In this implementation, an empty API key causes an LLM provider to be skipped. For an internal Hermes endpoint without authentication, configure it to accept the bearer token you supply (or use the endpoint's documented token convention); do not assume an empty key will be sent. Use a hostname/IP reachable **from inside the container**—`localhost` inside the AIOps container means that same container, not the host or another VM. Do not put real keys in Git.

With `LLM_ACTIVE_PROVIDER=auto`, the current implementation tries configured NVIDIA, Gemini, then Hermes providers (followed by any configured custom providers); unavailable providers are skipped and the deterministic diagnosis is used if none succeeds. Selecting `hermes` puts Hermes first in that order. The runtime provider switcher in the dashboard updates the active process only; it does not rewrite `.env`.

The Hermes host—not every AIOps container—needs the compute resources required by its selected model (often substantial GPU memory for large models). When Hermes is remote, the AIOps container can run without a GPU; it only needs network access to Hermes.

**RAG is separate from Hermes but embedded in the AIOps app.** The `chromadb` Python package is installed with the app; `RAGStore` indexes `rag/docs/` into a local persistent ChromaDB directory and queries it before the LLM call. No separate ChromaDB service or Hermes-side RAG installation is required. Docker Compose persists the index in `rag-data`. Chroma's default embedding function may need to fetch its embedding model on first use; if Chroma/embedding initialization fails, the code falls back to local lexical ranking. The model inference server receives the selected passages, not the vector database itself.

### Deployment architecture

```mermaid
flowchart LR
    U["Operator browser"] -->|HTTPS in production| P["Reverse proxy / ingress<br/>(TLS + authentication to add)"]
    P --> A["AIOps app<br/>FastAPI + dashboard + plugins + brain"]
    A --> V["Persistent rag-data volume<br/>embedded ChromaDB"]
    A --> R["Docker Engine or Kubernetes API<br/>(optional runtime integration)"]
    A --> N["5G NF REST APIs<br/>SMF / AMF / UPF / NRF / NSSF"]
    A --> D["Existing databases<br/>MySQL / TimescaleDB / MongoDB"]
    A --> H["Hermes endpoint<br/>(optional, separate host)"]
    A --> C["NVIDIA / Gemini API<br/>(optional alternative)"]
    L["Configured log file"] --> W["Optional app/main.py pipeline"]
    W --> D
```

The current `compose.yaml` builds and runs **only the AIOps app**. It does not install or start Hermes, a model, the 5G network functions, or the MySQL/TimescaleDB/MongoDB services. Those systems must already exist and be reachable if you want their live data. The RAG index is the exception: it is built locally from the checked-in runbooks and persisted in a Compose volume.

### Deployment, one step at a time

1. **Choose the scope:** use mock/runtime + rule mode for a UI/demo; use a lab deployment for live telemetry; choose a reachable Hermes or hosted LLM only if generated LLM diagnoses are needed.
2. **Prepare dependencies:** make the database, NF REST API, runtime API, and optional LLM endpoints reachable from the container network. Use read-only DB credentials where possible.
3. **Configure:** copy `.env.example` to `.env` and set only the endpoints/credentials you need. Never use `localhost` for a different host from inside the container.
4. **Build and start:** follow [Run with Docker Compose](#run-with-docker-compose), then check `docker compose ps`, `docker compose logs -f aiops`, `/api/info`, `/api/status`, and `/api/llm/config`.
5. **Secure before wider access:** place it behind TLS and authentication, restrict network access/CORS, protect LLM and database secrets, and review the approval/action endpoints. The Developer view's UI gate is not a substitute for API authentication.
6. **Deploy to a cluster if needed:** build/push the image to a registry, supply settings through ConfigMaps and Secrets, mount persistent storage for `/app/rag/chroma_db`, and expose it only through an authenticated TLS ingress. This repository does not currently include Kubernetes manifests or a Helm chart.

Start with **one AIOps replica**. Notifications, pending action approvals, WebSocket connections, and watcher history are held in process memory; a restart loses that transient state, and multiple replicas do not share it. ChromaDB's named volume persists the RAG index, but it does not make those other states shared or durable. Before scaling horizontally, move shared state and coordination to durable/shared services and add an explicit single-watcher/leader strategy.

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

> **Important:** `config/loader.py` reads `os.getenv(...)` directly—it does **not** automatically load a `.env` file when you start Python directly. Export variables in your shell (or process manager) before starting the server. Docker Compose injects variables from `.env.example` and, optionally, `.env`. Never commit API keys or `.env` files to Git.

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
| `HOST_PORT` | Docker Compose host port mapped to the app's port 8000 | `8000` |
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

### Run with Docker Compose

#### Requirements and defaults

- Docker Desktop with its Linux container engine (Windows/macOS), or Docker Engine on Linux.
- Docker Compose v2.24 or newer (`docker compose version`).

The Compose setup builds the API and dashboard from the included `Dockerfile`. It runs as a non-root user, maps host port `8000` to container port `8000`, and persists the ChromaDB/RAG index in the named `rag-data` volume. Defaults are `RUNTIME_MODE=mock` and `LLM_ACTIVE_PROVIDER=rule`, so a Docker daemon and LLM API key are not required. Live database/API panels still need their configured lab endpoints to be reachable from the container.

#### Configure and start

Compose loads `.env.example` as the default environment. To override settings, copy it to `.env` and edit that file; Compose loads `.env` after the example, so its values take precedence. For example:

**Windows PowerShell**

```powershell
Copy-Item .env.example .env
```

**Linux/macOS**

```bash
cp .env.example .env
```

Set `HOST_PORT` in `.env` to change the browser-facing port (for example, `HOST_PORT=8080`). The container still listens on port `8000`.

Validate and build/start:

```bash
docker compose config --quiet
docker compose up --build -d
```

Open **http://localhost:8000** (or the port configured by `HOST_PORT`). The API documentation is at `/docs`. Check container status and health with:

```bash
docker compose ps
docker compose logs --tail=100 -f aiops
```

#### Connect to a live lab

Edit `.env` to set the appropriate database credentials and reachable service addresses (see the environment-variable table above). For Docker runtime discovery, set `RUNTIME_MODE=docker` and configure `DOCKER_HOST` to a Docker daemon address reachable from the container. The default `DOCKER_HOST` in `config/config.yaml` targets the existing lab host; update it if your lab differs.

Do not expose Docker's unauthenticated TCP API on port `2375` to an untrusted network. Prefer a protected, restricted-access daemon endpoint; the app does not mount the host Docker socket by default.

#### Stop and clean up

```bash
docker compose down
```

This stops and removes the container while retaining the `rag-data` volume. To also delete the persisted RAG index, run `docker compose down --volumes`. Rebuild after code or dependency changes with `docker compose up --build -d`.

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
