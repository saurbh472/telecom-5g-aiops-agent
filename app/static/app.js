// app/static/app.js - NIRAL 5G AI TELECOM Dashboard Controller

let velocityChart = null;
let severityChart = null;
let currentLogFilter = "ALL";
let recentLogsData = [];
let isAutoRefreshActive = true;
let refreshIntervalTimer = null;
let selectedModalLog = null;

// Initialize Dashboard
document.addEventListener("DOMContentLoaded", () => {
    initClock();
    initCharts();
    fetchAllData();

    // Setup 3-second auto-refresh interval
    startAutoRefresh();
});

function startAutoRefresh() {
    if (refreshIntervalTimer) clearInterval(refreshIntervalTimer);
    refreshIntervalTimer = setInterval(() => {
        if (isAutoRefreshActive) {
            fetchAllData();
        }
    }, 3000);
}

function toggleAutoRefresh() {
    isAutoRefreshActive = !isAutoRefreshActive;
    const icon = document.getElementById("stream-toggle-icon");
    const btn = document.getElementById("btn-toggle-stream");

    if (isAutoRefreshActive) {
        icon.className = "fa-solid fa-pause";
        btn.title = "Pause Telemetry Stream";
        btn.style.color = "var(--accent-cyan)";
    } else {
        icon.className = "fa-solid fa-play";
        btn.title = "Resume Telemetry Stream";
        btn.style.color = "#fbbf24";
    }
}

function fetchAllData() {
    fetchSummaryMetrics();
    fetchMetricsHistory();
    fetchRecentLogs();
    fetchRecentFailures();
}

// Live Clock
function initClock() {
    function updateClock() {
        const now = new Date();
        document.getElementById("live-clock").textContent = now.toLocaleTimeString();
    }
    updateClock();
    setInterval(updateClock, 1000);
}

// Chart.js Initialization with Gradient Fills
function initCharts() {
    const ctxVelocity = document.getElementById("velocityChart").getContext("2d");
    
    // Create Cyber Gradients
    const gradCyan = ctxVelocity.createLinearGradient(0, 0, 0, 260);
    gradCyan.addColorStop(0, 'rgba(0, 242, 254, 0.35)');
    gradCyan.addColorStop(1, 'rgba(0, 242, 254, 0.0)');

    const gradPurple = ctxVelocity.createLinearGradient(0, 0, 0, 260);
    gradPurple.addColorStop(0, 'rgba(112, 0, 255, 0.35)');
    gradPurple.addColorStop(1, 'rgba(112, 0, 255, 0.0)');

    velocityChart = new Chart(ctxVelocity, {
        type: 'line',
        data: {
            labels: [],
            datasets: [
                {
                    label: 'Log Velocity (logs/s)',
                    data: [],
                    borderColor: '#00f2fe',
                    borderWidth: 2,
                    backgroundColor: gradCyan,
                    fill: true,
                    tension: 0.35,
                    pointRadius: 3,
                    pointHoverRadius: 6,
                    yAxisID: 'y'
                },
                {
                    label: 'ML Anomaly Score',
                    data: [],
                    borderColor: '#a855f7',
                    borderWidth: 2,
                    backgroundColor: gradPurple,
                    fill: true,
                    tension: 0.35,
                    pointRadius: 3,
                    pointHoverRadius: 6,
                    yAxisID: 'y1'
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            scales: {
                x: { 
                    grid: { color: 'rgba(255, 255, 255, 0.05)' }, 
                    ticks: { color: '#94a3b8', font: { family: 'JetBrains Mono', size: 10 } } 
                },
                y: { 
                    type: 'linear', 
                    display: true, 
                    position: 'left', 
                    grid: { color: 'rgba(255, 255, 255, 0.05)' }, 
                    ticks: { color: '#00f2fe' } 
                },
                y1: { 
                    type: 'linear', 
                    display: true, 
                    position: 'right', 
                    grid: { drawOnChartArea: false }, 
                    ticks: { color: '#a855f7' }, 
                    min: 0, 
                    max: 1 
                }
            },
            plugins: {
                legend: { labels: { color: '#f8fafc', font: { family: 'Outfit', weight: '600' } } }
            }
        }
    });

    const ctxSeverity = document.getElementById("severityChart").getContext("2d");
    severityChart = new Chart(ctxSeverity, {
        type: 'doughnut',
        data: {
            labels: ['INFO', 'WARN', 'ERROR', 'UNPARSED'],
            datasets: [{
                data: [0, 0, 0, 0],
                backgroundColor: ['#3b82f6', '#fbbf24', '#ef4444', '#c084fc'],
                borderWidth: 0,
                hoverOffset: 6
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { position: 'bottom', labels: { color: '#f8fafc', font: { family: 'Outfit' } } }
            }
        }
    });
}

// Fetch Summary Metrics & Diagnostic Payload
async function fetchSummaryMetrics() {
    try {
        const res = await fetch("/api/metrics/summary");
        if (!res.ok) return;
        const data = await res.json();

        // Update System Status Badge
        const badge = document.getElementById("system-status-badge");
        const statusText = document.getElementById("system-status-text");
        const riskLevelEl = document.getElementById("kpi-risk-level");
        
        const risk = data.risk_level || "NORMAL";
        riskLevelEl.textContent = risk;
        statusText.textContent = `SYSTEM ${risk}`;

        badge.className = "status-indicator-badge";
        if (risk === "WARNING") badge.classList.add("warning");
        else if (risk === "CRITICAL") badge.classList.add("critical");

        // Update Predictive Diagnosis Banner
        const diagCard = document.getElementById("diagnosis-card");
        const diagTitle = document.getElementById("diag-title");
        const diagBadge = document.getElementById("diag-location-badge");
        const diagDesc = document.getElementById("diag-description");
        const diagAction = document.getElementById("diag-remediation");
        const topoUpfNode = document.getElementById("topo-upf-node");

        if (data.diagnosis) {
            diagTitle.textContent = data.diagnosis.title || "Analyzing Telemetry...";
            diagBadge.textContent = `Root Cause Location: ${data.diagnosis.location || 'N/A'}`;
            diagDesc.textContent = data.diagnosis.description || "";
            diagAction.textContent = data.diagnosis.recommended_action || "";

            if (risk === "NORMAL") {
                diagCard.className = "diagnosis-card glass-card healthy";
                if (topoUpfNode) topoUpfNode.classList.remove("topo-critical");
            } else {
                diagCard.className = "diagnosis-card glass-card critical";
                if (topoUpfNode) topoUpfNode.classList.add("topo-critical");
            }
        }

        // Crash status text
        const crashEl = document.getElementById("kpi-crash-status");
        if (data.crash_detected) {
            crashEl.innerHTML = `<i class="fa-solid fa-skull"></i> CRASH DETECTED`;
            crashEl.style.color = "#ef4444";
        } else {
            crashEl.innerHTML = `<i class="fa-solid fa-circle-check"></i> Zero crashes detected`;
            crashEl.style.color = "#94a3b8";
        }

        // Anomaly Score & Meter Fill
        const anomVal = data.anomaly_score || 0;
        document.getElementById("kpi-anomaly-score").textContent = anomVal.toFixed(4);
        const anomPct = Math.min(Math.max(anomVal * 100, 5), 100);
        document.getElementById("anomaly-meter-fill").style.width = `${anomPct}%`;

        // Throughput Velocity
        document.getElementById("kpi-log-rate").textContent = data.log_rate.toFixed(1);
        document.getElementById("kpi-avg-interval").innerHTML = `<i class="fa-solid fa-bolt"></i> ${(data.avg_log_interval_ms || 0).toFixed(1)} ms avg interval`;

        // Error Rate
        document.getElementById("kpi-error-rate").textContent = (data.error_rate || 0).toFixed(1);
        document.getElementById("kpi-error-count").innerHTML = `<i class="fa-solid fa-bug"></i> ${data.error_count || 0} error logs in batch`;

        // Checkpoint Progress
        document.getElementById("kpi-progress-pct").textContent = Math.round(data.progress_pct || 0);
        document.getElementById("progress-fill").style.width = `${data.progress_pct || 0}%`;

    } catch (e) {
        console.error("Error fetching summary metrics:", e);
    }
}

// Fetch Metrics History for Charts
async function fetchMetricsHistory() {
    try {
        const res = await fetch("/api/metrics/history");
        if (!res.ok) return;
        const data = await res.json();

        const features = data.features || [];
        const predictions = data.predictions || [];

        if (features.length === 0) return;

        const labels = features.map(f => f.timestamp || "");
        const logRates = features.map(f => f.log_rate || 0);
        const anomalyScores = predictions.slice(-features.length).map(p => p.anomaly_score || 0);

        velocityChart.data.labels = labels;
        velocityChart.data.datasets[0].data = logRates;
        velocityChart.data.datasets[1].data = anomalyScores;
        velocityChart.update();

        // Severity Breakdown totals
        const latestF = features[features.length - 1] || {};
        const total = latestF.total_logs || 1;
        const errs = latestF.error_count || 0;
        const unparsed = latestF.unparsed_logs || 0;
        const warns = Math.round(total * 0.05);
        const info = Math.max(0, total - errs - unparsed - warns);

        severityChart.data.datasets[0].data = [info, warns, errs, unparsed];
        severityChart.update();

    } catch (e) {
        console.error("Error fetching metrics history:", e);
    }
}

// Fetch Parsed Logs Feed
async function fetchRecentLogs() {
    try {
        const res = await fetch("/api/logs/recent?limit=100");
        if (!res.ok) return;
        const data = await res.json();
        recentLogsData = data.logs || [];
        renderLogTable();
    } catch (e) {
        console.error("Error fetching recent logs:", e);
    }
}

// Render Log Table
function renderLogTable() {
    const tbody = document.getElementById("log-table-body");
    const searchVal = document.getElementById("log-search-input").value.toLowerCase();

    const filtered = recentLogsData.filter(log => {
        const matchesLevel = (currentLogFilter === "ALL") || (log.level === currentLogFilter);
        const matchesSearch = !searchVal || 
            (log.message && log.message.toLowerCase().includes(searchVal)) ||
            (log.component && log.component.toLowerCase().includes(searchVal)) ||
            (log.system && log.system.toLowerCase().includes(searchVal));

        return matchesLevel && matchesSearch;
    });

    document.getElementById("log-counter-text").textContent = `Showing ${filtered.length} of ${recentLogsData.length} Telemetry Events`;

    if (filtered.length === 0) {
        tbody.innerHTML = `<tr><td colspan="7" style="text-align:center; color:#64748b; padding:1.5rem;">No matching logs found.</td></tr>`;
        return;
    }

    tbody.innerHTML = filtered.map((log, index) => {
        let badgeClass = "lvl-info";
        if (log.level === "ERROR") badgeClass = "lvl-error";
        else if (log.level === "WARN") badgeClass = "lvl-warn";
        else if (log.level === "UNPARSED") badgeClass = "lvl-unparsed";

        let chipClass = "chip-generic";
        if (log.format === "UPF_3GPP") chipClass = "chip-upf";
        else if (log.format === "JSON") chipClass = "chip-json";
        else if (log.format === "SYSLOG") chipClass = "chip-syslog";
        else if (log.format === "KEY_VALUE") chipClass = "chip-kv";

        return `
            <tr onclick="openLogModal(${index})">
                <td style="color:#00f2fe; font-weight:600; font-family:'JetBrains Mono'; font-size:0.78rem;">${log.timestamp || '--'}</td>
                <td><span class="chip ${chipClass}">${log.format || 'GENERIC'}</span></td>
                <td><span style="color:#60a5fa; font-weight:600;">${log.system || 'SYSTEM'}</span></td>
                <td><strong>${log.component || 'CORE'}</strong></td>
                <td><span class="badge-level ${badgeClass}">${log.level}</span></td>
                <td class="msg-cell">${escapeHtml(log.message || '')}</td>
                <td><button class="btn-subtle" style="padding:0.25rem 0.6rem; font-size:0.75rem;" onclick="event.stopPropagation(); openLogModal(${index})"><i class="fa-solid fa-eye"></i></button></td>
            </tr>
        `;
    }).join("");
}

// Open Log Record Payloads Inspector Modal
function openLogModal(index) {
    selectedModalLog = recentLogsData[index];
    if (!selectedModalLog) return;

    const overlay = document.getElementById("log-modal-overlay");
    const content = document.getElementById("modal-content");

    content.innerHTML = `
        <div class="modal-grid">
            <div class="modal-field">
                <label>Timestamp</label>
                <div>${selectedModalLog.timestamp || 'N/A'}</div>
            </div>
            <div class="modal-field">
                <label>Log Format Specification</label>
                <div><span class="chip chip-upf">${selectedModalLog.format || 'GENERIC'}</span></div>
            </div>
            <div class="modal-field">
                <label>Source Subsystem</label>
                <div>${selectedModalLog.system || 'UNKNOWN'}</div>
            </div>
            <div class="modal-field">
                <label>Component Node</label>
                <div>${selectedModalLog.component || 'CORE'}</div>
            </div>
        </div>
        <div style="margin-bottom: 0.5rem; font-weight:700; color:var(--text-muted); font-size:0.8rem;">RAW PAYLOAD / STACK TRACE:</div>
        <pre class="modal-code-block">${escapeHtml(JSON.stringify(selectedModalLog, null, 2))}</pre>
    `;

    overlay.classList.add("active");
}

function closeLogModal(e) {
    const overlay = document.getElementById("log-modal-overlay");
    overlay.classList.remove("active");
}

function copyModalContent() {
    if (!selectedModalLog) return;
    navigator.clipboard.writeText(JSON.stringify(selectedModalLog, null, 2));
    alert("Log JSON copied to clipboard!");
}

function exportLogsJSON() {
    const dataStr = "data:text/json;charset=utf-8," + encodeURIComponent(JSON.stringify(recentLogsData, null, 2));
    const downloadAnchor = document.createElement('a');
    downloadAnchor.setAttribute("href", dataStr);
    downloadAnchor.setAttribute("download", `5g_telemetry_logs_${Date.now()}.json`);
    document.body.appendChild(downloadAnchor);
    downloadAnchor.click();
    downloadAnchor.remove();
}

// Fetch Failure Traces
async function fetchRecentFailures() {
    try {
        const res = await fetch("/api/failures/recent");
        if (!res.ok) return;
        const data = await res.json();
        const failures = data.failures || [];

        const badge = document.getElementById("failure-count-badge");
        badge.textContent = `${failures.length} Failures Stored`;

        const container = document.getElementById("failure-list-container");
        if (failures.length === 0) {
            container.innerHTML = `<div class="empty-state"><i class="fa-solid fa-circle-check"></i> No unparsed failures or binary corruptions logged.</div>`;
            return;
        }

        container.innerHTML = failures.map(f => `
            <div class="failure-item">
                <i class="fa-solid fa-triangle-exclamation"></i>
                <div style="width:100%;">
                    <span style="color:#94a3b8; font-size:0.75rem;">[${f.timestamp || ''}] [${f.component}]</span>
                    <div style="margin-top:0.2rem; color:#f8fafc;">${escapeHtml(f.raw_line || '')}</div>
                </div>
            </div>
        `).join("");

    } catch (e) {
        console.error("Error fetching failures:", e);
    }
}

// Filter logic
function setLogFilter(level, btnEl) {
    currentLogFilter = level;
    document.querySelectorAll(".filter-btn").forEach(btn => btn.classList.remove("active"));
    btnEl.classList.add("active");
    renderLogTable();
}

function filterLogTable() {
    renderLogTable();
}

// Trigger Pipeline Run via API
async function triggerPipelineRun() {
    const btn = document.getElementById("btn-run-pipeline");
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> Running Stream...`;

    try {
        const res = await fetch("/api/pipeline/run", { method: "POST" });
        const data = await res.json();
        console.log("Pipeline run response:", data);
        setTimeout(() => {
            btn.disabled = false;
            btn.innerHTML = `<i class="fa-solid fa-play"></i> Run Streaming Pipeline`;
            fetchAllData();
        }, 3000);
    } catch (e) {
        alert("Failed to start pipeline: " + e);
        btn.disabled = false;
        btn.innerHTML = `<i class="fa-solid fa-play"></i> Run Streaming Pipeline`;
    }
}

function escapeHtml(str) {
    return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}
