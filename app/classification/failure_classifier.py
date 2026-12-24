# app/classification/failure_classifier.py

import re


class FailureClassifier:

    def __init__(self):

        # =====================================================
        # 🔥 CRASH SIGNATURE PATTERNS
        # =====================================================

        self.crash_patterns = [

            r"\.\./src/",

            r"segmentation fault",

            r"core dumped",

            r"assert",

            r"panic",

            r"fatal",

            r"stack trace",

            r"traceback",

            r"exception",

            r"gtp-path\.c",

            r"context\.c"
        ]

    # =========================================================
    # 🔥 MAIN CLASSIFIER
    # =========================================================

    def classify(self, line):

        # =====================================================
        # 🔥 SAFE NORMALIZATION
        # =====================================================

        if line is None:

            return None

        line = line.strip()

        # =====================================================
        # 🔥 IGNORE EMPTY LINES
        # =====================================================

        if not line:

            return None

        # =====================================================
        # 🔥 CRASH SIGNATURE
        # =====================================================

        if self.is_crash_signature(line):

            return "CRASH_SIGNATURE"

        # =====================================================
        # 🔥 BINARY / CORRUPTION
        # =====================================================

        if self.is_binary_data(line):

            return "BINARY_DATA"

        # =====================================================
        # 🔥 TRUNCATED / PARTIAL
        # =====================================================

        if self.is_truncated(line):

            return "TRUNCATED_LOG"

        # =====================================================
        # 🔥 UNKNOWN FORMAT
        # =====================================================

        return "UNKNOWN_FORMAT"

    # =========================================================
    # 🔥 CRASH DETECTION
    # =========================================================

    def is_crash_signature(self, line):

        line_lower = line.lower()

        for pattern in self.crash_patterns:

            if re.search(pattern, line_lower):

                return True

        return False

    # =========================================================
    # 🔥 BINARY / CORRUPTION DETECTION
    # =========================================================

    def is_binary_data(self, line):

        if not line:

            return False

        # =====================================================
        # 🔥 PRINTABLE CHARACTER RATIO
        # =====================================================

        printable_count = sum(

            1 for c in line

            if c.isprintable()
        )

        ratio = printable_count / len(line)

        # =====================================================
        # 🔥 NON-ASCII / WEIRD CHARS
        # =====================================================

        weird_chars = sum(

            1 for c in line

            if ord(c) > 127
        )

        # =====================================================
        # 🔥 TRUE CORRUPTION SIGNAL
        # =====================================================

        # many strange unicode chars
        if weird_chars > 10:

            return True

        # almost unreadable text
        if ratio < 0.30:

            return True

        return False

    # =========================================================
    # 🔥 TRUNCATED / PARTIAL LOGS
    # =========================================================

    def is_truncated(self, line):

        # =====================================================
        # 🔥 VERY SMALL SUSPICIOUS LOGS
        # =====================================================

        if len(line) < 8:

            return True

        # =====================================================
        # 🔥 INCOMPLETE TIMESTAMP LOG
        # =====================================================

        if re.match(r"^\d{4}-\d{2}", line):
            line_upper = line.upper()
            if (
                "INFO" not in line_upper
                and "ERROR" not in line_upper
                and "WARN" not in line_upper
                and "DEBUG" not in line_upper
            ):
                return True

        return False