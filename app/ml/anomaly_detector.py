
# app/ml/anomaly_detector.py

import numpy as np

from sklearn.ensemble import IsolationForest


class AnomalyDetector:

    def __init__(self):

        # =====================================================
        # 🔥 ISOLATION FOREST MODEL
        # =====================================================

        self.model = IsolationForest(

            n_estimators=100,
            contamination=0.05,
            random_state=42
        )

        self.is_trained = False

    # =========================================================
    # 🔥 FEATURE VECTOR CREATION
    # =========================================================

    def build_feature_vector(self, features):

        vector = [

            features.get("error_rate", 0),

            features.get("parse_error_rate", 0),

            features.get("threshold_event_count", 0),

            features.get("avg_log_interval", 0),

            features.get("log_rate", 0),

            features.get("unparsed_logs", 0),

            features.get("crash_detected", 0)
        ]

        return np.array(vector).reshape(1, -1)

    # =========================================================
    # 🔥 INITIAL TRAINING
    # =========================================================

    def train(self, feature_history):
        if len(feature_history) < 5:
            print("⚠️ Not enough data to train model")
            return

        X_list = []
        for item in feature_history:
            if isinstance(item, dict):
                X_list.append(self.build_feature_vector(item)[0])
            else:
                X_list.append(item)

        X = np.array(X_list)
        self.model.fit(X)
        self.is_trained = True

        print(
            f"🧠 Isolation Forest trained "
            f"on {len(feature_history)} samples"
        )

    # =========================================================
    # 🔥 ANOMALY PREDICTION
    # =========================================================

    def predict(self, features):
        if not self.is_trained:
            # Heuristic calculation if training not complete yet
            err_rate = features.get("error_rate", 0)
            parse_rate = features.get("parse_error_rate", 0)
            crashes = features.get("crash_detected", 0)
            heur_score = min(1.0, round(err_rate * 0.4 + parse_rate * 0.3 + crashes * 0.5, 4))
            return heur_score, self.classify_risk(heur_score)

        vector = self.build_feature_vector(features)
        raw_score = self.model.decision_function(vector)[0]

        # Convert raw decision score to 0.0 - 1.0 anomaly scale
        # IsolationForest: raw_score < 0 is anomalous, raw_score > 0 is normal
        anomaly_score = max(0.0, min(1.0, round(0.5 - (raw_score * 2.0), 4)))

        # Factor in critical flags
        if features.get("crash_detected", 0) == 1:
            anomaly_score = max(anomaly_score, 0.92)
        elif features.get("error_rate", 0) > 0.5:
            anomaly_score = max(anomaly_score, 0.85)
        elif features.get("parse_error_rate", 0) > 0.2:
            anomaly_score = max(anomaly_score, 0.70)

        risk_level = self.classify_risk(anomaly_score)
        return anomaly_score, risk_level

    def classify_risk(self, score):
        if score >= 0.70:
            return "CRITICAL"
        elif score >= 0.30:
            return "WARNING"
        else:
            return "NORMAL"

