class RiskEngine:

    def evaluate(self, features, anomaly_score):

        score = 0

        score += features.get(
            "crash_signatures", 0
        ) * 20

        score += features.get(
            "binary_failures", 0
        ) * 10

        score += (
            features.get(
                "parse_error_rate", 0
            ) * 15
        )

        score += features.get(
            "unknown_formats", 0
        ) * 2

        score += features.get(
            "truncated_logs", 0
        )

        score += anomaly_score * 50

        if score >= 80:

            level = "CRITICAL"

        elif score >= 30:

            level = "WARNING"

        else:

            level = "NORMAL"

        return score, level

    # =====================================================
    # RISK ENGINE V2
    # =====================================================

    def evaluate_with_history(

        self,

        features,

        anomaly_score,

        historical_features

    ):

        score, level = self.evaluate(

            features,

            anomaly_score
        )

        # ====================================
        # No history available
        # ====================================

        if not historical_features or len(historical_features) < 5:
            return score, level

        # ====================================
        # Recent history
        # ====================================
        recent = historical_features[-5:]

        def safe_get(x, key):
            if isinstance(x, dict):
                return x.get(key, 0)
            return 0

        parse_rates = [safe_get(x, "parse_error_rate") for x in recent]
        avg_parse_error = sum(parse_rates) / len(recent) if recent else 0

        binary_counts = [safe_get(x, "binary_failures") for x in recent]
        avg_binary = sum(binary_counts) / len(recent) if recent else 0

        # ====================================
        # Trend Detection
        # ====================================
        current_parse = features.get("parse_error_rate", 0)
        current_binary = features.get("binary_failures", 0)

        # ====================================
        # Degradation
        # ====================================
        if avg_parse_error > 0 and current_parse > avg_parse_error * 2:
            score += 15

        if avg_binary > 0 and current_binary > avg_binary * 2:
            score += 20

        # ====================================
        # Repeated failures
        # ====================================
        repeated_failure_batches = sum(1 for batch in recent if safe_get(batch, "binary_failures") > 0)

        if repeated_failure_batches >= 3:
            score += 20

        # ====================================
        # Final Mapping
        # ====================================
        if score >= 100:
            level = "CRITICAL"
        elif score >= 40:
            level = "WARNING"
        else:
            level = "NORMAL"

        return score, level