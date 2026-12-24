# app/ml/prediction_repository.py

from datetime import datetime

from app.storage.db import Database


class PredictionRepository:

    def insert(
        self,
        component,
        anomaly_score,
        risk_level
    ):
        conn = None
        cursor = None
        try:
            conn = Database.get_connection()
            cursor = conn.cursor()

            query = """
            INSERT INTO predictions (
                timestamp,
                component,
                anomaly_score,
                risk_level
            )
            VALUES (%s, %s, %s, %s)
            """

            values = (
                datetime.now(),
                component,
                anomaly_score,
                risk_level
            )

            cursor.execute(query, values)
            conn.commit()

            print(
                f"💾 Prediction stored "
                f"(score={anomaly_score}, "
                f"risk={risk_level})"
            )
        except Exception as e:
            print(f"⚠️ Failed to insert prediction: {e}")
        finally:
            if cursor:
                try:
                    cursor.close()
                except Exception:
                    pass
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass