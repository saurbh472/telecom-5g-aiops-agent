import sys
import json
import re
from datetime import datetime

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

from app.parser.universal_parser import UniversalLogParser
from app.risk.risk_engine import RiskEngine
from app.ml.anomaly_detector import AnomalyDetector
from app.features.feature_engine import FeatureEngine
from app.classification.failure_classifier import FailureClassifier


def test_parser_and_pipeline():
    print("🧪 Running Universal Log Parser & Pipeline Tests...\n")
    parser = UniversalLogParser()

    test_logs = [
        # 1. UPF / Niralos Format
        "2026-03-17 05-10-30-794: [niralos] [upf] [INFO]: upf_time_threshold_cb() triggered! urr=0x7fc2318e9b00 (../src/upf/context.c:855)",
        "2026-03-17 05-10-30-919: [niralos] [upf] [Error]: error in upf_time_crash",
        
        # 2. JSON Format
        '{"timestamp": "2026-03-17 05:12:00", "level": "ERROR", "system": "5gcore", "component": "SMF", "message": "N4 Session Establishment Failed - Cause: 54 Request Rejected"}',
        
        # 3. Syslog Format
        "Mar 17 05:10:30 node-01 amf[4512]: [ERROR] Registration rejection for SUPI imsi-208930000000001",
        
        # 4. Key-Value Format
        'time="2026-03-17 05:15:00" level=warn service=UPF msg="GTP-U buffer usage high threshold exceeded" node_id=upf-south',
        
        # 5. Generic Timestamped Format
        "2026-03-17 05:20:00 [NSSF] [WARN]: Slice Selection failed for SST=1 SD=000001"
    ]

    parsed_batch = []
    print("--- PARSING TEST LOGS ---")
    for idx, raw in enumerate(test_logs, 1):
        res = parser.parse(raw)
        assert res is not None, f"Failed to parse sample #{idx}: {raw}"
        print(f"Sample #{idx} [{res['format']}]: Level={res['level']} | Component={res['component']} | Msg={res['message'][:50]}...")
        parsed_batch.append(res)

    print("\n✅ All log formats successfully parsed!")

    # Test Feature Extraction
    engine = FeatureEngine()
    features = engine.extract(parsed_batch)
    print("\n--- EXTRACTED FEATURES ---")
    for k, v in features.items():
        print(f"  {k}: {v}")

    # Test Anomaly Detector & Risk Engine
    detector = AnomalyDetector()
    risk_engine = RiskEngine()

    feature_history = [features for _ in range(10)]
    detector.train(feature_history)
    anomaly_score, risk_level = detector.predict(features)

    risk_score, risk_level = risk_engine.evaluate_with_history(
        features=features,
        anomaly_score=anomaly_score,
        historical_features=feature_history
    )

    print(f"\n--- ML & RISK EVALUATION ---")
    print(f"  Anomaly Score: {anomaly_score}")
    print(f"  Risk Score:    {risk_score}")
    print(f"  Risk Level:    {risk_level}")

    assert risk_level in ["NORMAL", "WARNING", "CRITICAL"], "Invalid risk level returned!"
    print("\n🎉 ALL TESTS PASSED SUCCESSFULLY!")


if __name__ == "__main__":
    test_parser_and_pipeline()
