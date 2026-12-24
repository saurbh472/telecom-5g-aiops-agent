# app/storage/offset_repository.py

from app.storage.db import Database


class OffsetRepository:

    def get_offset(self, file_name):
        conn = None
        cursor = None
        try:
            conn = Database.get_connection()
            cursor = conn.cursor()

            query = """
            SELECT last_position
            FROM file_offsets
            WHERE file_name = %s
            """

            cursor.execute(
                query,
                (file_name,)
            )

            row = cursor.fetchone()
            if row:
                return row[0]
            return 0
        except Exception as e:
            print(f"⚠️ Failed to get offset: {e}")
            return 0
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

    def save_offset(self, file_name, position):
        conn = None
        cursor = None
        try:
            conn = Database.get_connection()
            cursor = conn.cursor()

            query = """
            INSERT INTO file_offsets (
                file_name,
                last_position
            )
            VALUES (%s, %s)

            ON DUPLICATE KEY UPDATE
            last_position = VALUES(last_position)
            """

            cursor.execute(
                query,
                (
                    file_name,
                    int(position)
                )
            )

            conn.commit()
        except Exception as e:
            print(f"⚠️ Failed to save offset: {e}")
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