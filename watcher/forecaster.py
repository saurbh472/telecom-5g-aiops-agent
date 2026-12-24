# watcher/forecaster.py
"""
Short-Horizon Operational Forecasting & Live Walk-Forward Backtesting Engine.

Designed for live 5G Core AIOps without requiring years of historical data:
- Uses Damped Holt's Linear Exponential Smoothing (level + damped trend) on recent
  1-minute TimescaleDB hypertable buckets (last 30-180 minutes).
- Self-validates every series via Walk-Forward Backtesting (80% train -> 20% holdout)
  to report honest, auditable MAE, RMSE, sMAPE, and Backtest Accuracy %.
- Generates prioritized proactive operational insights (packet drop risk, UE/slice
  capacity runway, latency drift, and container crash-loop / MTBF risk).
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple


def _holt_damped_fit_forecast(
    values: List[float],
    horizon: int = 15,
    alpha: float = 0.35,
    beta: float = 0.15,
    phi: float = 0.85,
    lower_bound: float = 0.0,
    upper_bound: Optional[float] = None,
) -> Tuple[List[float], List[float], List[float], float, float]:
    """
    Fit Damped Holt's Linear Trend model and forecast `horizon` steps ahead.
    Returns: (forecast, lower_95, upper_95, residual_std, trend_slope)
    """
    n = len(values)
    if n == 0:
        zeros = [0.0] * horizon
        return zeros, zeros, zeros, 0.0, 0.0
    if n == 1:
        v = max(lower_bound, float(values[0]))
        if upper_bound is not None:
            v = min(upper_bound, v)
        arr = [round(v, 3)] * horizon
        return arr, arr, arr, 0.0, 0.0

    level = float(values[0])
    trend = float(values[1] - values[0]) if n >= 2 else 0.0
    residuals: List[float] = []

    for i in range(1, n):
        pred = level + phi * trend
        obs = float(values[i])
        residuals.append(obs - pred)
        prev_level = level
        level = alpha * obs + (1.0 - alpha) * pred
        trend = beta * (level - prev_level) + (1.0 - beta) * phi * trend

    res_std = (
        math.sqrt(sum(r * r for r in residuals) / max(1, len(residuals)))
        if residuals
        else 0.0
    )

    fc: List[float] = []
    lo: List[float] = []
    hi: List[float] = []
    phi_sum = 0.0
    for h in range(1, horizon + 1):
        phi_sum += phi ** h
        raw = level + phi_sum * trend
        raw = max(lower_bound, raw)
        if upper_bound is not None:
            raw = min(upper_bound, raw)
        margin = 1.96 * res_std * math.sqrt(h)
        l_val = max(lower_bound, raw - margin)
        u_val = raw + margin
        if upper_bound is not None:
            u_val = min(upper_bound, u_val)
        fc.append(round(raw, 3))
        lo.append(round(l_val, 3))
        hi.append(round(u_val, 3))

    return fc, lo, hi, round(res_std, 4), round(trend, 4)


def walk_forward_backtest(
    values: List[float],
    lower_bound: float = 0.0,
    upper_bound: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Honest walk-forward 1-step-ahead backtest on the last 20% of real observations.
    Computes MAE, RMSE, sMAPE, and Backtest Accuracy % (100 - sMAPE).
    """
    n = len(values)
    if n < 8:
        return {
            "status": "insufficient_samples",
            "train_samples": n,
            "test_samples": 0,
            "mae": None,
            "rmse": None,
            "smape_pct": None,
            "accuracy_pct": None,
            "note": f"Need >= 8 buckets for walk-forward backtest (have {n}).",
        }

    split = max(5, int(n * 0.8))
    if split >= n:
        split = n - 2

    abs_errs: List[float] = []
    sq_errs: List[float] = []
    smape_terms: List[float] = []
    within_band = 0

    for t in range(split, n):
        hist = values[:t]
        fc, lo, hi, _, _ = _holt_damped_fit_forecast(
            hist, horizon=1, lower_bound=lower_bound, upper_bound=upper_bound
        )
        pred = fc[0]
        actual = float(values[t])
        err = abs(actual - pred)
        abs_errs.append(err)
        sq_errs.append(err * err)
        if lo[0] - 1e-6 <= actual <= hi[0] + 1e-6:
            within_band += 1
        # Scale-stabilized sMAPE: avoids false 200% penalty on sub-millisecond near-zero jitter
        denom = max(abs(actual) + abs(pred), 1.0)
        smape_terms.append((2.0 * err / denom) * 100.0)

    test_n = len(abs_errs)
    mae = round(sum(abs_errs) / test_n, 4)
    rmse = round(math.sqrt(sum(sq_errs) / test_n), 4)
    smape_pct = round(sum(smape_terms) / test_n, 2)
    accuracy_pct = round(max(0.0, min(100.0, 100.0 - smape_pct)), 2)
    coverage_pct = round((within_band / test_n) * 100.0, 1)

    return {
        "status": "validated",
        "method": "Walk-Forward 80/20 Holdout (Damped Holt)",
        "train_samples": split,
        "test_samples": test_n,
        "mae": mae,
        "rmse": rmse,
        "smape_pct": smape_pct,
        "accuracy_pct": accuracy_pct,
        "ci95_coverage_pct": coverage_pct,
    }


def build_series_forecast(
    series_id: str,
    title: str,
    unit: str,
    points: List[Tuple[str, float]],
    horizon_min: int = 15,
    warn_threshold: Optional[float] = None,
    crit_threshold: Optional[float] = None,
    lower_bound: float = 0.0,
    upper_bound: Optional[float] = None,
) -> Dict[str, Any]:
    """Build complete forecast + backtest benchmark payload for one KPI time-series."""
    vals = [float(v) for _, v in points]
    labels = [str(ts) for ts, _ in points]

    fc, lo, hi, res_std, slope = _holt_damped_fit_forecast(
        vals,
        horizon=horizon_min,
        lower_bound=lower_bound,
        upper_bound=upper_bound,
    )
    backtest = walk_forward_backtest(vals, lower_bound=lower_bound, upper_bound=upper_bound)

    current_val = round(vals[-1], 3) if vals else 0.0
    predicted_end = fc[-1] if fc else current_val
    predicted_peak = max(fc) if fc else current_val

    direction = "stable"
    if slope > 0.05:
        direction = "rising"
    elif slope < -0.05:
        direction = "falling"

    eta_crit_min: Optional[int] = None
    if crit_threshold is not None:
        for idx, v in enumerate(fc, start=1):
            if v >= crit_threshold:
                eta_crit_min = idx
                break

    risk = "LOW"
    if crit_threshold is not None and (current_val >= crit_threshold or predicted_peak >= crit_threshold):
        risk = "HIGH"
    elif warn_threshold is not None and (current_val >= warn_threshold or predicted_peak >= warn_threshold):
        risk = "MEDIUM"

    return {
        "id": series_id,
        "title": title,
        "unit": unit,
        "sample_count": len(vals),
        "horizon_minutes": horizon_min,
        "current": current_val,
        "predicted_15m": predicted_end,
        "predicted_peak": predicted_peak,
        "trend_slope": slope,
        "direction": direction,
        "risk": risk,
        "warn_threshold": warn_threshold,
        "crit_threshold": crit_threshold,
        "eta_critical_min": eta_crit_min,
        "residual_std": res_std,
        "history_labels": labels[-45:],
        "history_values": [round(v, 3) for v in vals[-45:]],
        "forecast_values": fc,
        "ci_lower": lo,
        "ci_upper": hi,
        "backtest": backtest,
    }


def evaluate_container_stability(
    containers: List[Dict[str, Any]],
    forensics_map: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Rank 5G Core containers by crash-loop / instability risk & estimated MTBF."""
    fmap = forensics_map or {}
    now = datetime.now(timezone.utc)
    rows: List[Dict[str, Any]] = []

    for c in containers:
        cname = str(c.get("name", ""))
        status = str(c.get("status", "unknown")).lower()
        rc = int(c.get("restart_count", 0) or 0)
        oom = bool(c.get("oom_killed", False))
        exit_code = int(c.get("exit_code", 0) or 0)
        f = fmap.get(cname) or {}
        rc = max(rc, int(f.get("restart_count", 0) or 0))
        has_crash = bool(f.get("crash_lines")) or oom or exit_code not in (0, 143)

        # Estimate uptime & MTBF
        started_str = str(c.get("started_at") or "")
        uptime_min = 0.0
        if started_str:
            try:
                dt = datetime.fromisoformat(started_str.replace("Z", "+00:00"))
                uptime_min = max(0.0, (now - dt).total_seconds() / 60.0)
            except Exception:
                pass

        risk_score = 5
        if status != "running":
            risk_score = 98
        else:
            if rc >= 5:
                risk_score += 55
            elif rc >= 2:
                risk_score += 32
            elif rc == 1:
                risk_score += 14
            if has_crash:
                risk_score += 28
            if oom:
                risk_score += 30
            if float(c.get("memory_pct") or 0.0) >= 75.0:
                risk_score += 20
        risk_score = min(99, risk_score)

        risk_level = "HIGH" if risk_score >= 65 else ("MEDIUM" if risk_score >= 30 else "LOW")
        mtbf_label = (
            f"~{max(1, int(round(max(uptime_min, 15.0) / max(1, rc))))}m"
            if rc >= 2
            else ("Stable" if status == "running" else "Down")
        )
        rows.append({
            "container": cname,
            "status": status,
            "restart_count": rc,
            "has_crash_signature": has_crash,
            "oom_killed": oom,
            "cpu_pct": c.get("cpu_pct", 0.0),
            "memory_mb": c.get("memory_mb", 0.0),
            "memory_pct": c.get("memory_pct", 0.0),
            "uptime_min": round(uptime_min, 1),
            "mtbf_estimate": mtbf_label,
            "risk_score": risk_score,
            "risk_level": risk_level,
            "reason": f.get("probable_cause") or ("Running normally" if status == "running" else "Container stopped"),
        })

    rows.sort(key=lambda r: (-r["risk_score"], -r["restart_count"], r["container"]))
    return rows


def synthesize_proactive_insights(
    forecasts: List[Dict[str, Any]],
    stability: List[Dict[str, Any]],
    slice_max_ues: int = 100,
    ml_pred_summary: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Produce concise, ranked, operator-ready predictive insights with NIRAL AI prompts."""
    insights: List[Dict[str, Any]] = []

    # 1. Container crash-loop / instability predictions
    high_risk_nfs = [s for s in stability if s["risk_level"] == "HIGH"]
    for nf in high_risk_nfs[:2]:
        insights.append({
            "priority": "HIGH",
            "category": "CRASH_RISK",
            "title": f"High Crash-Loop Risk on {nf['container']} (Risk {nf['risk_score']}/100)",
            "summary": (
                f"{nf['container']} has restarted {nf['restart_count']}x (est. MTBF {nf['mtbf_estimate']}). "
                f"{nf['reason'][:160]}"
            ),
            "recommendation": f"Inspect core dump / crash signature on {nf['container']} before next service interruption.",
            "ai_prompt": f"Analyze why {nf['container']} has {nf['restart_count']} restarts and how to prevent the next crash.",
        })

    # 2. Forecast threshold breach insights
    for fc in forecasts:
        if fc["risk"] == "HIGH":
            eta = f" within ~{fc['eta_critical_min']} min" if fc.get("eta_critical_min") else ""
            insights.append({
                "priority": "HIGH",
                "category": "FORECAST_BREACH",
                "title": f"Predicted {fc['title']} Breach{eta}",
                "summary": (
                    f"Current {fc['current']}{fc['unit']} is trending {fc['direction']} toward "
                    f"{fc['predicted_peak']}{fc['unit']} (critical threshold {fc['crit_threshold']}{fc['unit']})."
                ),
                "recommendation": f"Pre-emptively inspect {fc['title']} pipeline and prepare SDN reroute or scaling.",
                "ai_prompt": f"Explain why {fc['title']} is trending toward {fc['predicted_peak']}{fc['unit']} and what action to take.",
            })
        elif fc["risk"] == "MEDIUM":
            insights.append({
                "priority": "MEDIUM",
                "category": "FORECAST_DRIFT",
                "title": f"Elevated {fc['title']} Forecast ({fc['predicted_15m']}{fc['unit']} in 15m)",
                "summary": (
                    f"15-minute damped Holt forecast predicts {fc['predicted_15m']}{fc['unit']} "
                    f"(current {fc['current']}{fc['unit']}, trend: {fc['direction']})."
                ),
                "recommendation": "Monitor trend and verify upstream NF/interface health.",
                "ai_prompt": f"Check what is driving the {fc['title']} trend ({fc['current']}{fc['unit']} -> {fc['predicted_15m']}{fc['unit']}).",
            })

    # 3. UE / Slice Capacity Runway
    ue_fc = next((f for f in forecasts if f["id"] == "active_ues"), None)
    if ue_fc and slice_max_ues > 0:
        util_pct = round((ue_fc["predicted_peak"] / slice_max_ues) * 100.0, 1)
        insights.append({
            "priority": "HIGH" if util_pct >= 80 else ("MEDIUM" if util_pct >= 50 else "LOW"),
            "category": "CAPACITY",
            "title": f"5G Slice Capacity Headroom: {util_pct}% Projected Peak ({int(round(ue_fc['predicted_peak']))}/{slice_max_ues} UEs)",
            "summary": (
                f"Active UEs currently at {int(round(ue_fc['current']))}, projected at "
                f"{int(round(ue_fc['predicted_15m']))} in 15 min against configured slice limit of {slice_max_ues} UEs."
            ),
            "recommendation": (
                "Headroom is healthy for current load."
                if util_pct < 50
                else "Consider increasing maxUeCount or adding a secondary slice/UPF instance."
            ),
            "ai_prompt": "Evaluate current 5G slice capacity and UE growth trend.",
        })

    # 4. MySQL network_ai ML Anomaly Rate summary
    if ml_pred_summary and ml_pred_summary.get("total", 0) > 0:
        anom_pct = round((ml_pred_summary.get("non_normal", 0) / ml_pred_summary["total"]) * 100.0, 1)
        insights.append({
            "priority": "MEDIUM" if anom_pct >= 20 else "LOW",
            "category": "ML_BASELINE",
            "title": f"IsolationForest Anomaly Rate: {anom_pct}% across {ml_pred_summary['total']} Recent Windows",
            "summary": (
                f"MySQL network_ai logged {ml_pred_summary.get('critical', 0)} CRITICAL and "
                f"{ml_pred_summary.get('warning', 0)} WARNING ML anomaly windows."
            ),
            "recommendation": "Correlate anomalous windows with AMF/SMF restarts and UPF drop spikes.",
            "ai_prompt": "Summarize recent ML anomaly predictions and correlate them with core alarms.",
        })

    if not insights:
        insights.append({
            "priority": "LOW",
            "category": "HEALTHY",
            "title": "All Short-Horizon 5G Core Forecasts Within Normal SLA Bounds",
            "summary": "No threshold breaches or crash-loop risks predicted over the next 15 minutes.",
            "recommendation": "Continue passive 2s telemetry monitoring.",
            "ai_prompt": "Check 5G core health",
        })

    order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    insights.sort(key=lambda x: order.get(x["priority"], 3))
    return insights
