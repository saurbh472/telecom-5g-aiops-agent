# app/ingestion/log_reader.py


class LogReader:

    def __init__(self, file_path):

        self.file_path = file_path

    def stream_lines(self, start_position=0):

        # =====================================================
        # 🔥 OPEN IN BINARY MODE
        # =====================================================

        with open(
            self.file_path,
            "rb"
        ) as f:

            # =================================================
            # 🔥 REAL BYTE OFFSET SEEK
            # =================================================

            f.seek(start_position)

            while True:

                # =============================================
                # 🔥 READ RAW BYTES
                # =============================================

                raw_line = f.readline()

                if not raw_line:
                    break

                # =============================================
                # 🔥 TRUE BYTE OFFSET
                # =============================================

                current_position = f.tell()

                # =============================================
                # 🔥 SAFE DECODE
                # =============================================

                line = raw_line.decode(
                    "utf-8",
                    errors="ignore"
                )

                yield {

                    "line": line,

                    "position": current_position
                }