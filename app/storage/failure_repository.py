from app.storage.db import Database
from datetime import datetime


class FailureRepository:

    def insert_batch(self, component, raw_lines):
        if not raw_lines:
            return

        conn = None
        cursor = None
        try:
            conn = Database.get_connection()
            cursor = conn.cursor()

            query = """
            INSERT INTO raw_failures (timestamp, component, raw_line)
            VALUES (%s, %s, %s)
            """

            values = [
                (datetime.now(), component, line)
                for line in raw_lines
            ]

            cursor.executemany(query, values)
            conn.commit()
        except Exception as e:
            print(f"⚠️ Failed to insert raw failures: {e}")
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