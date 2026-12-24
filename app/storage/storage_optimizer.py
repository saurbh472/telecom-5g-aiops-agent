# app/storage/storage_optimizer.py

class StorageOptimizer:

    def __init__(self):
        self.last_signature = None

    def should_store_features(self, features):

        # 🔥 Build compact behavior signature
        signature = (
            round(features.get("log_rate", 0), 1),
            round(features.get("avg_log_interval", 0), 3),
            round(features.get("error_rate", 0), 3),
            round(features.get("parse_error_rate", 0), 3),
            features.get("crash_detected", 0)
        )

        # First insert
        if self.last_signature is None:
            self.last_signature = signature
            return True

        # Same behavior → skip storage
        if signature == self.last_signature:
            return False

        # Behavior changed → store
        self.last_signature = signature
        return True

    def optimize_failures(self, failed_samples, max_store=20):

        # 🔥 Remove duplicates
        unique = list(set(failed_samples))

        # 🔥 Limit storage
        return unique[:max_store]