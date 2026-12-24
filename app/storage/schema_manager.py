# app/storage/schema_manager.py

from app.storage.db import Database


class SchemaManager:

    def init_tables(self):

        conn = Database.get_connection()
        cursor = conn.cursor()

        # =====================================================
        # 🔹 FEATURES TABLE
        # =====================================================

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS features (
            id INT AUTO_INCREMENT PRIMARY KEY,
            component VARCHAR(50),
            timestamp DATETIME,
            total_logs INT,
            error_count INT,
            error_rate FLOAT,
            threshold_event_count INT,
            avg_log_interval FLOAT,
            log_rate FLOAT,
            unparsed_logs INT,
            parse_error_rate FLOAT,
            crash_detected INT
        )
        """)

        # =====================================================
        # 🔹 RAW FAILURES TABLE
        # =====================================================

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS raw_failures (
            id INT AUTO_INCREMENT PRIMARY KEY,
            timestamp DATETIME,
            component VARCHAR(50),
            raw_line TEXT
        )
        """)

        # =====================================================
        # 🔹 FILE OFFSETS TABLE
        # =====================================================

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS file_offsets (
            id INT AUTO_INCREMENT PRIMARY KEY,
            file_name VARCHAR(255) UNIQUE,
            last_position BIGINT
        )
        """)


        # =====================================================
        # 🔹 PREDICTIONS TABLE
        # =====================================================

        cursor.execute("""
        CREATE TABLE IF NOT EXISTS predictions (
        id INT AUTO_INCREMENT PRIMARY KEY,
        timestamp DATETIME,
        component VARCHAR(50),
        anomaly_score FLOAT,
        risk_level VARCHAR(20)
        )
        """)

        # =====================================================
        # 🔥 CREATE INDEXES
        # =====================================================

        self.create_indexes(cursor)

        conn.commit()

        cursor.close()
        conn.close()

        print("✅ Database tables verified/created")

    # =========================================================
    # 🔥 INDEX MANAGEMENT
    # =========================================================

    def create_indexes(self, cursor):

        indexes = [

            (
                "idx_features_timestamp",
                """
                CREATE INDEX idx_features_timestamp
                ON features(timestamp)
                """
            ),

            (
                "idx_features_component_time",
                """
                CREATE INDEX idx_features_component_time
                ON features(component, timestamp)
                """
            ),

            (
                "idx_failures_timestamp",
                """
                CREATE INDEX idx_failures_timestamp
                ON raw_failures(timestamp)
                """
            )
        ]

        for index_name, query in indexes:

            # =================================================
            # 🔍 CHECK IF INDEX EXISTS
            # =================================================

            cursor.execute("""
                SELECT COUNT(1)
                FROM information_schema.statistics
                WHERE table_schema = DATABASE()
                AND index_name = %s
            """, (index_name,))

            result = cursor.fetchone()

            # 🔥 IMPORTANT FIX
            # clear remaining unread results
            cursor.fetchall()

            exists = result[0]

            # =================================================
            # 🔥 CREATE INDEX IF MISSING
            # =================================================

            if not exists:

                print(f"🔧 Creating index: {index_name}")

                cursor.execute(query)

            else:

                print(
                    f"✅ Index already exists: "
                    f"{index_name}"
                )
