# app/storage/feature_repository.py

from app.storage.db import Database
from datetime import datetime
from mysql.connector import Error
import time


class FeatureRepository:

    def insert(self, component, features):

        retries = 3

        for attempt in range(retries):

            conn = None
            cursor = None

            try:
                conn = Database.get_connection()
                cursor = conn.cursor()

                query = """
                INSERT INTO features (
                    component,
                    timestamp,
                    total_logs,
                    error_count,
                    error_rate,
                    threshold_event_count,
                    avg_log_interval,
                    log_rate,
                    unparsed_logs,
                    parse_error_rate,
                    crash_detected
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s
                )
                """

                values = (
                    component,
                    datetime.now(),
                    features.get("total_logs", 0),
                    features.get("error_count", 0),
                    features.get("error_rate", 0),
                    features.get("threshold_event_count", 0),
                    features.get("avg_log_interval", 0),
                    features.get("log_rate", 0),
                    features.get("unparsed_logs", 0),
                    features.get("parse_error_rate", 0),
                    features.get("crash_detected", 0)
                )

                cursor.execute(query, values)
                conn.commit()

                print("💾 Features inserted successfully")

                return True

            except Error as e:

                print(
                    f"⚠️ DB insert failed "
                    f"(attempt {attempt + 1}/{retries})"
                )

                print(f"⚠️ Error: {e}")

                # wait before retry
                time.sleep(2)

            finally:

                try:
                    if cursor:
                        cursor.close()

                    if conn:
                        conn.close()

                except Exception:
                    pass

        print("🚨 Failed to insert features after retries")

        return False