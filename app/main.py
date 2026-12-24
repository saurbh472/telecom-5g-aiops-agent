import os
import sys
from collections import deque

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

from app.ingestion.log_reader import LogReader
from app.parser.universal_parser import UniversalLogParser
from app.features.feature_engine import FeatureEngine
from app.risk.risk_engine import RiskEngine
from app.classification.failure_classifier import FailureClassifier
from app.ml.anomaly_detector import AnomalyDetector
from app.ml.prediction_repository import PredictionRepository
from app.storage.schema_manager import SchemaManager
from app.storage.feature_repository import FeatureRepository
from app.storage.failure_repository import FailureRepository
from app.storage.offset_repository import OffsetRepository
from app.storage.storage_optimizer import StorageOptimizer
from app.config import Config


def main():
    print("🚀 Starting Universal Log Processing Pipeline (Streaming Mode)...\n")

    # =========================================================
    # 🔥 INIT DATABASE
    # =========================================================
    schema = SchemaManager()
    schema.init_tables()

    # =========================================================
    # 🔥 REPOSITORIES & OPTIMIZER
    # =========================================================
    feature_repo = FeatureRepository()
    failure_repo = FailureRepository()
    offset_repo = OffsetRepository()
    prediction_repo = PredictionRepository()
    optimizer = StorageOptimizer()

    # =========================================================
    # 🔥 ML & RISK ENGINES
    # =========================================================
    detector = AnomalyDetector()
    risk_engine = RiskEngine()
    feature_history = deque(maxlen=500)

    # =========================================================
    # 🔥 CORE COMPONENTS
    # =========================================================
    reader = LogReader(Config.LOG_PATH)
    parser = UniversalLogParser()
    classifier = FailureClassifier()
    engine = FeatureEngine(Config.TIME_WINDOW)

    # =========================================================
    # 🔥 LOAD SAVED OFFSET
    # =========================================================
    saved_offset = offset_repo.get_offset(Config.LOG_PATH)

    current_file_size = 0
    if os.path.exists(Config.LOG_PATH):
        current_file_size = os.path.getsize(Config.LOG_PATH)

    if saved_offset > current_file_size:
        print("⚠️ Saved offset larger than file size (File reset/truncated)")
        print("🔄 Resetting offset to 0")
        saved_offset = 0
        offset_repo.save_offset(Config.LOG_PATH, 0)

    print(f"📌 Resuming from byte offset: {saved_offset}")
    print(f"📦 File size: {current_file_size} bytes")

    # =========================================================
    # 🔥 CONFIG & RUNTIME STATE
    # =========================================================
    batch_size = 5000
    parsed_logs = []
    batch_failed_count = 0
    failed_samples = []
    total_lines = 0
    last_position = saved_offset

    failure_stats = {
        "CRASH_SIGNATURE": 0,
        "BINARY_DATA": 0,
        "TRUNCATED_LOG": 0,
        "UNKNOWN_FORMAT": 0,
        "EMPTY_LINE": 0
    }

    # =========================================================
    # 🔥 STREAM LOGS
    # =========================================================
    for item in reader.stream_lines(saved_offset):
        line = item["line"]
        last_position = item["position"]
        total_lines += 1

        line = line.strip()
        if not line:
            continue

        # Universal multi-format parser
        parsed = parser.parse(line)

        if parsed:
            parsed_logs.append(parsed)
        else:
            batch_failed_count += 1
            failure_type = classifier.classify(line)

            if failure_type in failure_stats:
                failure_stats[failure_type] += 1

            if len(failed_samples) < 20:
                failed_samples.append(f"[{failure_type}] {line}")

        # Batch progress print every 50,000 lines
        if total_lines % 50000 == 0:
            print(f"⚡ Streaming progress: {total_lines:,} lines processed (Offset: {last_position:,})")

        # Process batch when buffer threshold is reached
        if (len(parsed_logs) + batch_failed_count) >= batch_size:
            process_batch(
                parsed_logs=parsed_logs,
                failed_count=batch_failed_count,
                total_lines=total_lines,
                engine=engine,
                failed_samples=failed_samples,
                failure_stats=failure_stats,
                feature_repo=feature_repo,
                failure_repo=failure_repo,
                optimizer=optimizer,
                detector=detector,
                prediction_repo=prediction_repo,
                risk_engine=risk_engine,
                feature_history=feature_history
            )

            # Save offset checkpoint
            offset_repo.save_offset(Config.LOG_PATH, last_position)

            # Reset batch buffers
            parsed_logs = []
            batch_failed_count = 0
            failed_samples = []
            failure_stats = {
                "CRASH_SIGNATURE": 0,
                "BINARY_DATA": 0,
                "TRUNCATED_LOG": 0,
                "UNKNOWN_FORMAT": 0,
                "EMPTY_LINE": 0
            }

    # =========================================================
    # 🔥 PROCESS REMAINING LOGS
    # =========================================================
    if parsed_logs or batch_failed_count:
        process_batch(
            parsed_logs=parsed_logs,
            failed_count=batch_failed_count,
            total_lines=total_lines,
            engine=engine,
            failed_samples=failed_samples,
            failure_stats=failure_stats,
            feature_repo=feature_repo,
            failure_repo=failure_repo,
            optimizer=optimizer,
            detector=detector,
            prediction_repo=prediction_repo,
            risk_engine=risk_engine,
            feature_history=feature_history
        )

    # Save final offset position
    offset_repo.save_offset(Config.LOG_PATH, last_position)
    print(f"📌 Final offset saved: {last_position}")
    print("\n✅ Streaming pipeline completed successfully!")


def process_batch(
    parsed_logs,
    failed_count,
    total_lines,
    engine,
    failed_samples,
    failure_stats,
    feature_repo,
    failure_repo,
    optimizer,
    detector,
    prediction_repo,
    risk_engine,
    feature_history
):
    print(f"\n📦 Processing batch of {len(parsed_logs)} parsed / {failed_count} unparsed logs...")

    # Extract features
    features = engine.extract(parsed_logs)
    total = len(parsed_logs) + failed_count

    features["unparsed_logs"] = failed_count
    features["parse_error_rate"] = (failed_count / total) if total else 0
    features["crash_signatures"] = failure_stats["CRASH_SIGNATURE"]
    features["binary_failures"] = failure_stats["BINARY_DATA"]
    features["truncated_logs"] = failure_stats["TRUNCATED_LOG"]
    features["unknown_formats"] = failure_stats["UNKNOWN_FORMAT"]

    features["crash_detected"] = (
        1 if (features["crash_signatures"] > 5 or features["binary_failures"] > 20) else 0
    )

    # Prevent ML poisoning: Append healthy feature dictionaries to sliding history
    if features["crash_detected"] == 0:
        feature_history.append(features)

    # Train / Predict with Anomaly Detector
    if len(feature_history) >= 20:
        # Re-train model periodically
        if not detector.is_trained or len(feature_history) % 10 == 0:
            detector.train(list(feature_history))
        anomaly_score, _ = detector.predict(features)
    else:
        anomaly_score = 0.0

    # Risk Engine Evaluation with Trend History
    risk_score, risk_level = risk_engine.evaluate_with_history(
        features=features,
        anomaly_score=anomaly_score,
        historical_features=list(feature_history)
    )

    print(f"🎯 Risk Score: {risk_score} | 🚦 Risk Level: {risk_level} | 🧠 Anomaly Score: {anomaly_score}")

    if features["crash_detected"]:
        print("🚨 POSSIBLE SYSTEM CRASH DETECTED")

    # Store Features if not duplicate signature
    if optimizer.should_store_features(features):
        feature_repo.insert("UNIVERSAL", features)

    # Store Prediction
    prediction_repo.insert(
        component="UNIVERSAL",
        anomaly_score=anomaly_score,
        risk_level=risk_level
    )

    # Store Failure Samples
    optimized_failures = optimizer.optimize_failures(failed_samples, max_store=20)
    if optimized_failures:
        failure_repo.insert_batch("UNIVERSAL", optimized_failures)

    if parsed_logs:
        sample_fmt = parsed_logs[0].get("format", "UNKNOWN")
        print(f"💡 Detected Log Format Sample: [{sample_fmt}] - {parsed_logs[0]}")


if __name__ == "__main__":
    main()
