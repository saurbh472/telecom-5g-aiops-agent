import sys
from app.storage.db import Database

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')


def check_tables():
    print("🔍 Inspecting stored analytical and predictive data in MySQL ('network_ai')...\n")
    conn = Database.get_connection()
    cursor = conn.cursor(dictionary=True)

    tables = ["features", "predictions", "raw_failures", "file_offsets"]
    for t in tables:
        cursor.execute(f"SELECT COUNT(*) as count FROM {t}")
        res = cursor.fetchone()
        count = res["count"] if res else 0
        print(f"📊 Table [{t}]: {count} records stored.")

    print("\n--- SAMPLE STORED PREDICTIONS ---")
    cursor.execute("SELECT * FROM predictions ORDER BY id DESC LIMIT 5")
    for row in cursor.fetchall():
        print(row)

    print("\n--- SAMPLE STORED ANALYTICAL FEATURES ---")
    cursor.execute("SELECT * FROM features ORDER BY id DESC LIMIT 5")
    for row in cursor.fetchall():
        print(row)

    cursor.close()
    conn.close()


if __name__ == "__main__":
    check_tables()
