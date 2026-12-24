# app/config.py

import os

class Config:
    DB_HOST = os.getenv("DB_HOST", "192.168.2.7")
    DB_PORT = int(os.getenv("DB_PORT", 3306))
    DB_USER = os.getenv("DB_USER", "root")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")
    DB_NAME = os.getenv("DB_NAME", "network_ai")
    LOG_PATH = os.getenv("LOG_PATH", "app/upf.log")
    TIME_WINDOW = int(os.getenv("TIME_WINDOW", 60))  # seconds