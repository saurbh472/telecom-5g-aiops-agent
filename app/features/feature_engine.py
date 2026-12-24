# app/features/feature_engine.py

from collections import defaultdict


class FeatureEngine:

    def __init__(self, time_window=60):
        self.time_window = time_window

    def extract(self, parsed_logs):
        features = defaultdict(int)

        threshold_events = 0

        # Build timestamps ONCE
        timestamps = sorted(
            [log["timestamp"] for log in parsed_logs if log]
        )

        # Process logs
        for log in parsed_logs:
            if not log:
                continue

            level = log["level"].lower()
            msg = log["message"]

            if level == "error":
                features["error_count"] += 1
            elif level == "warn":
                features["warn_count"] += 1
            elif level == "info":
                features["info_count"] += 1

            if "upf_time_threshold_cb" in msg:
                threshold_events += 1

        total = len(parsed_logs)

        # Basic features
        features["total_logs"] = total
        features["error_rate"] = (
            features["error_count"] / total if total else 0
        )
        features["threshold_event_count"] = threshold_events

        # 🔥 Interval calculation (FIXED)
        if len(timestamps) > 1:
            deltas = [
                (timestamps[i] - timestamps[i - 1]).total_seconds()
                for i in range(1, len(timestamps))
            ]

            # Keep intervals > 1 ms
            deltas = [d for d in deltas if d > 0.001]

            if deltas:
                features["avg_log_interval"] = sum(deltas) / len(deltas)
            else:
                features["avg_log_interval"] = 0
        else:
            features["avg_log_interval"] = 0

        # 🔥 NEW: Log rate (VERY IMPORTANT)
        if len(timestamps) > 1:
            duration = (timestamps[-1] - timestamps[0]).total_seconds()
            features["log_rate"] = total / duration if duration > 0 else 0
        else:
            features["log_rate"] = 0

        return dict(features)